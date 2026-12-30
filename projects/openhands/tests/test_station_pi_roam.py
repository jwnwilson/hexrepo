"""Pi Roam's plugin answers questions about its sessions, one line at a time."""

import json
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from fake_notion import FakeNotion
from station_world import NOW, PULL, Service, World

from notion_station import pi_roam
from notion_station.board import NOT_SET_UP
from notion_station.calls import NotFound, ServiceError
from notion_station.notion import Status
from notion_station.pi_roam import PiRoamAgent

Question = dict[str, Any]


class Plugin:
    """Answers each line as soon as it is written."""

    def __init__(self, answer: Callable[[Question], object]) -> None:
        self.lines: list[str] = []
        self._answer = answer
        self._answers: list[str] = []

    def write(self, text: str) -> None:
        self.lines.append(text)
        self._answers.append(json.dumps(self._answer(json.loads(text))) + "\n")

    def flush(self) -> None:
        pass

    def readline(self) -> str:
        return self._answers.pop(0)


def agent_with(plugin: Any) -> PiRoamAgent:
    return PiRoamAgent(plugin, plugin)


def test_asks_one_question_per_line() -> None:
    plugin = Plugin(lambda _: {"ok": None})
    text = "Fix the footer\nand add 🎉"

    agent_with(plugin).start("c-1", "/tasks/p1", text, "Footer")

    (line,) = plugin.lines
    assert line.count("\n") == 1
    assert line.endswith("\n")
    assert json.loads(line) == {
        "ask": "start",
        "conversation": "c-1",
        "folder": "/tasks/p1",
        "text": text,
        "title": "Footer",
    }


@pytest.mark.parametrize(
    "answer", ["", "secret nonsense\n", '{"error": "failed"}\n', '{"ok": 4}\n', "[]\n"]
)
def test_a_bad_answer_is_a_service_error(answer: str) -> None:
    agent = PiRoamAgent(StringIO(answer), StringIO())

    with pytest.raises(ServiceError) as error:
        agent.status("private-id")

    assert not isinstance(error.value, NotFound)
    assert "secret" not in str(error.value)
    assert "private-id" not in str(error.value)


def test_an_unknown_session_is_not_found() -> None:
    agent = PiRoamAgent(StringIO('{"error": "not_found"}\n'), StringIO())

    with pytest.raises(NotFound):
        agent.last_message("c-1")


def test_needs_nothing_from_openhands() -> None:
    # The Pi Roam image has only this package and httpx
    code = (
        "import sys, notion_station.pi_roam\n"
        "print([m for m in sys.modules if m.split('.')[0] in {'harness', 'jwt'}])"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        env={"PYTHONPATH": str(Path(__file__).parents[1] / "src")},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "[]"


def answer_from(world: World, question: Question) -> object:
    """What the plugin does, with the sessions of these tests."""
    values = {name: value for name, value in question.items() if name != "ask"}
    conversation = values.pop("conversation")
    match question["ask"]:
        case "start":
            world.start(conversation, values["folder"], values["text"], values["title"])
            return {"ok": None}
        case "has_message":
            since = datetime.fromisoformat(values["since"])
            return {"ok": world.has_message(conversation, values["text"], since)}
        case name:
            return {"ok": getattr(world, name)(conversation, *values.values())}


def test_a_whole_task_through_the_pipe(tmp_path: Path) -> None:
    world = World()
    world.add("p1")
    plugin = Plugin(lambda question: answer_from(world, question))
    service = Service(world, tmp_path, NOW, agent=agent_with(plugin))
    service.switch(is_on=True)

    service.run()
    service.finish_turn()
    assert world.status_of("p1") == Status.BLOCKED

    world.owner_says("The blue one")
    service.run()
    world.pull = PULL
    service.finish_turn()
    assert world.status_of("p1") == Status.IN_REVIEW

    world.approved = True
    service.run()
    assert world.status_of("p1") == Status.DONE
    assert [json.loads(line)["ask"] for line in plugin.lines].count("start") == 1
    assert "The blue one" in world.messages[1]


def test_answers_one_board_request(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    notion = FakeNotion()
    notion.add(1, "To Do", "Fix 🎉")

    @contextmanager
    def connect(_: Path) -> Iterator[tuple[Any, None]]:
        yield notion.board(), None

    monkeypatch.setattr(pi_roam, "connect", connect)
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("NOTION_VIEW_ID", "view")

    def ask(line: str) -> Any:
        monkeypatch.setattr(sys, "stdin", StringIO(line))
        assert pi_roam.main(["--board"]) == 0
        (answer,) = capsys.readouterr().out.splitlines()
        return json.loads(answer)

    assert ask('{"do": "list"}\n')["ok"]["isOn"] is False
    (tmp_path / "on").touch()
    answer = ask('{"do": "list"}\n')["ok"]
    assert answer["isOn"] is True
    assert "Fix 🎉" in str(answer["columns"])
    assert ask("nonsense\n")["error"] == "invalid"


def test_the_board_says_when_notion_is_not_set_up() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "notion_station.pi_roam", "--board"],
        env={"PYTHONPATH": str(Path(__file__).parents[1] / "src")},
        input='{"do": "list"}\n',
        capture_output=True,
        text=True,
        check=True,
    )

    assert json.loads(result.stdout)["message"] == NOT_SET_UP
    assert "Traceback" not in result.stderr
    script = Path(__file__).parents[2] / "pi_roam/image/notion-tasks"
    assert NOT_SET_UP.replace("'", """'"'"'""") in script.read_text()
