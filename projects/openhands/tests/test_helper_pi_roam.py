"""Pi Roam's plugin answers questions about its sessions, one line at a time."""

import json
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from fake_notion import FakeNotion, id_of
from helper_world import NOW, PULL, Service, World

from harness_helper.adaptor.files import ProjectChoice
from harness_helper.adaptor.pi_roam import PiRoamAgent
from harness_helper.domain.errors import NoSandbox, NotFound, ServiceError
from harness_helper.domain.models import Notice, Status, Task
from harness_helper.domain.task_board import NOT_SET_UP, VIEW_UNKNOWN
from harness_helper.interactor import connections, pi_roam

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

    agent_with(plugin).start(
        "c-1", "/tasks/p1", text, "Footer", "aipet", needs_sandbox=True
    )

    (line,) = plugin.lines
    assert line.count("\n") == 1
    assert line.endswith("\n")
    assert json.loads(line) == {
        "ask": "start",
        "conversation": "c-1",
        "folder": "/tasks/p1",
        "text": text,
        "title": "Footer",
        "project": "aipet",
        "sandbox": "yes",
    }


def test_asks_to_rename_a_session() -> None:
    plugin = Plugin(lambda _: {"ok": None})

    agent_with(plugin).rename("c-1", "HEX-7 - Footer")

    (line,) = plugin.lines
    question = {"ask": "rename", "conversation": "c-1", "title": "HEX-7 - Footer"}
    assert json.loads(line) == question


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


def test_reads_why_a_turn_failed() -> None:
    plugin = Plugin(lambda _: {"ok": "No model"})

    assert agent_with(plugin).failure("c-1", NOW) == "No model"

    assert json.loads(plugin.lines[0]) == {"ask": "failure", "conversation": "c-1"}
    with pytest.raises(ServiceError, match="unexpected"):
        agent_with(Plugin(lambda _: {"ok": None})).failure("c-1", NOW)


def test_half_an_emoji_does_not_break_what_comes_next() -> None:
    agent = PiRoamAgent(StringIO('{"ok": "Bad \\ud83d"}\n'), StringIO())

    assert agent.failure("c-1", None) == "Bad ?"


def test_asks_about_sandboxes() -> None:
    plugin = Plugin(lambda question: {"ok": question["ask"] == "free_sandbox" or None})

    assert agent_with(plugin).has_free_sandbox() is True
    agent_with(plugin).release("c-1")

    assert json.loads(plugin.lines[1]) == {"ask": "release", "conversation": "c-1"}


def test_shows_waiting_tasks() -> None:
    plugin = Plugin(lambda _: {"ok": None})
    task = Task("p1", "Footer", "To Do", NOW, None, task_id="HEX-7")

    agent_with(plugin).show_waiting([task])

    question = json.loads(plugin.lines[0])
    assert (question["ask"], question["conversation"]) == ("waiting", "")
    since = int(NOW.timestamp() * 1000)
    shown = [{"id": "p1", "name": "HEX-7 - Footer", "since": since}]
    assert json.loads(question["tasks"]) == shown


def test_asks_whether_a_project_allows_only_sandboxes() -> None:
    plugin = Plugin(lambda _: {"ok": True})

    assert agent_with(plugin).is_sandbox_only("aipet") is True

    question = {"ask": "sandbox_only", "conversation": "", "project": "aipet"}
    assert json.loads(plugin.lines[0]) == question
    # Never taken as "no", which would start the task on the server
    with pytest.raises(ServiceError):
        agent_with(Plugin(lambda _: {"ok": None})).is_sandbox_only("aipet")


def test_says_when_the_sandbox_is_taken() -> None:
    agent = PiRoamAgent(StringIO('{"error": "no_sandbox"}\n'), StringIO())

    with pytest.raises(NoSandbox):
        agent.start("c-1", "/tasks/p1", "Go", "Footer", "aipet", needs_sandbox=True)


def test_an_unknown_session_is_not_found() -> None:
    agent = PiRoamAgent(StringIO('{"error": "not_found"}\n'), StringIO())

    with pytest.raises(NotFound):
        agent.last_message("c-1")


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ('Done.\n<!-- suggestions: ["Open a PR"] -->\n', "Done."),
        ('<!-- suggestions: ["a"] -->', ""),
        ('Done. <!-- suggestions: ["a"] -->', "Done."),
        # A dropped task's marker is read from what is left, so the line must not hide it
        (
            'Task dropped.\n<!-- task: closed -->\n<!-- suggestions: ["Reopen it"] -->',
            "Task dropped.\n<!-- task: closed -->",
        ),
        ("Kept <!-- a note -->", "Kept <!-- a note -->"),
    ],
)
def test_hidden_suggestions_stay_out_of_notion(message: str, expected: str) -> None:
    agent = PiRoamAgent(StringIO(json.dumps({"ok": message}) + "\n"), StringIO())

    assert agent.last_message("c-1") == expected


def test_needs_nothing_from_openhands() -> None:
    # The Pi Roam image has only this package and httpx
    code = (
        "import sys, harness_helper.interactor.pi_roam\n"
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
            names = ("folder", "text", "title", "project")
            where = {"needs_sandbox": values["sandbox"] == "yes"}
            world.start(conversation, *(values[name] for name in names), **where)
            return {"ok": None}
        case "sandbox_only":
            return {"ok": world.is_sandbox_only(values["project"])}
        case "waiting":
            return {"ok": None}
        case "has_message":
            since = datetime.fromisoformat(values["since"])
            return {"ok": world.has_message(conversation, values["text"], since)}
        case "notify":
            links = values["task"] or None, values["pull"] or None
            owners = tuple(filter(None, values["owners"].split("\n")))
            words = values["title"], values["text"]
            world.notify(Notice(conversation, *words, owners, *links))
            return {"ok": None}
        case "failure":
            return {"ok": world.failure(conversation, None)}
        case name:
            return {"ok": getattr(world, name)(conversation, *values.values())}


def test_a_whole_task_through_the_pipe(tmp_path: Path) -> None:
    world = World()
    world.add("p1")
    plugin = Plugin(lambda question: answer_from(world, question))
    station = Service(world, tmp_path, NOW, agent=agent_with(plugin))
    station.switch(is_on=True)

    station.run()
    station.finish_turn()
    assert world.status_of("p1") == Status.BLOCKED

    world.owner_says("The blue one")
    station.run()
    world.pull = PULL
    station.finish_turn()
    assert world.status_of("p1") == Status.IN_REVIEW

    world.approved = True
    station.run()
    assert world.status_of("p1") == Status.DONE
    assert [json.loads(line)["ask"] for line in plugin.lines].count("start") == 1
    assert "The blue one" in world.messages[1]
    assert len(world.notices) == 2


@pytest.fixture
def notion(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeNotion:
    notion = FakeNotion()

    def client(_: str) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(notion), base_url="http://x")

    monkeypatch.setattr(connections, "notion_client", client)
    settings = {
        "STATE_DIRECTORY": str(tmp_path),
        "NOTION_TOKEN": "x",
        "NOTION_DATABASE_ID": "db",
        "NOTION_VIEW_ID": "view",
        "TASK_REPOSITORY": "o/hexrepo",
    }
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    return notion


@pytest.fixture
def ask(
    notion: FakeNotion,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Callable[[str], Any]:
    def ask(line: str) -> Any:
        monkeypatch.setattr(sys, "stdin", StringIO(line))
        assert pi_roam.main(["--board"]) == 0
        (answer,) = capsys.readouterr().out.splitlines()
        return json.loads(answer)

    return ask


def test_answers_one_board_request(
    notion: FakeNotion, ask: Callable[[str], Any], tmp_path: Path
) -> None:
    notion.add(1, "To Do", "Fix 🎉")

    assert ask('{"do": "list"}\n')["ok"]["isOn"] is False
    (tmp_path / "on").touch()
    answer = ask('{"do": "list"}\n')["ok"]
    assert answer["isOn"] is True
    assert "Fix 🎉" in str(answer["columns"])
    assert ask("nonsense\n")["error"] == "invalid"


def test_choosing_a_view_repairs_the_board(
    notion: FakeNotion, ask: Callable[[str], Any], tmp_path: Path
) -> None:
    notion.views[id_of(7)] = ([notion.add(1, "To Do", "mine")], "ds")
    (tmp_path / "view.json").write_text("half")

    assert ask('{"do": "list"}\n')["message"] == VIEW_UNKNOWN
    link = f"https://www.notion.so/tasks?v={id_of(7)}"
    assert ask(json.dumps({"do": "view", "link": link})) == {"ok": {}}
    assert "mine" in str(ask('{"do": "list"}\n'))


def test_a_new_setting_ends_an_older_choice(
    notion: FakeNotion, ask: Callable[[str], Any], tmp_path: Path
) -> None:
    old = {"view": id_of(7), "instead_of": "an older setting"}
    (tmp_path / "view.json").write_text(json.dumps(old))

    assert "ok" in ask('{"do": "list"}\n')
    assert not (tmp_path / "view.json").exists()


def test_the_board_changes_the_project_for_tasks_without_one(
    notion: FakeNotion, ask: Callable[[str], Any], tmp_path: Path
) -> None:
    def default() -> object:
        return ask('{"do": "list"}\n')["ok"]["projects"]["default"]

    assert default() == "Hexrepo"
    assert ask('{"do": "project", "name": " My  tools "}\n') == {"ok": {}}
    assert default() == "My tools"
    assert ProjectChoice(tmp_path, "Hexrepo").default() == "My tools"


def test_the_board_says_when_notion_is_not_set_up() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "harness_helper.interactor.pi_roam", "--board"],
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


def test_sends_a_message_to_the_owners_of_a_task() -> None:
    plugin = Plugin(lambda _: {"ok": None})
    notice = Notice(
        "c-1", "Footer needs you", "Which?", ("Ana", "Ben"), None, "ftp://x"
    )

    agent_with(plugin).notify(notice)

    assert json.loads(plugin.lines[0]) == {
        "ask": "notify",
        "conversation": "c-1",
        "title": "Footer needs you",
        "text": "Which?",
        "owners": "Ana\nBen",
        "task": "",
        "pull": "",
    }
