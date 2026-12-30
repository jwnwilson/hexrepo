import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from notion_station import main as station_main
from notion_station.calls import ServiceError
from notion_station.main import Station, build_prompt, check, run_safely
from notion_station.notion import PageGone, Status
from notion_station.rules import MAX_TASKS_PER_DAY, TIME_LIMIT, Task
from notion_station.state import Store

NOW = datetime(2027, 1, 5, 9, 0, tzinfo=UTC)
LINK = "https://github.com/me/hexrepo/pull/9"


class Crash(Exception):
    """The server lost power."""


@dataclass
class World:
    """Notion, OpenHands and GitHub together. `fail` names the call that breaks."""

    tasks: dict[str, Status] = field(default_factory=dict)
    text: str | None = "Change the footer."
    sessions: dict[str, str] = field(default_factory=dict)
    prompts: list[str] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)
    links: dict[str, str] = field(default_factory=dict)
    pull_request: str | None = None
    stopped: list[str] = field(default_factory=list)
    fail: dict[str, Exception] = field(default_factory=dict)
    fail_after: dict[str, Exception] = field(default_factory=dict)
    board_problems: tuple[str, ...] = ()

    def _maybe_fail(self, name: str) -> None:
        if name in self.fail:
            raise self.fail[name]

    def ready_tasks(self) -> tuple[Task, ...]:
        self._maybe_fail("ready_tasks")
        ready = [page for page, at in self.tasks.items() if at is Status.READY]
        return tuple(Task(page, f"Task {page}") for page in ready)

    def read(self, page_id: str) -> str | None:
        return self.text

    def update(
        self,
        page_id: str,
        status: Status,
        *,
        pull_request: str | None = None,
        conversation: str | None = None,
    ) -> None:
        self._maybe_fail("update")
        self.tasks[page_id] = status
        if pull_request:
            self.links[page_id] = pull_request
        if "update" in self.fail_after:
            raise self.fail_after["update"]

    def comment(self, page_id: str, text: str) -> None:
        self._maybe_fail("comment")
        self.comments.append(text)

    def problems(self) -> tuple[str, ...]:
        return self.board_problems

    def status(self, conversation_id: str) -> str | None:
        self._maybe_fail("status")
        return self.sessions.get(conversation_id)

    def start(self, conversation_id: str, folder: str, prompt: str) -> None:
        self._maybe_fail("start")
        assert conversation_id not in self.sessions
        self.sessions[conversation_id] = "running"
        self.prompts.append(prompt)
        if "start" in self.fail_after:
            raise self.fail_after["start"]

    def stop(self, conversation_id: str) -> None:
        self._maybe_fail("stop")
        self.sessions[conversation_id] = "paused"
        self.stopped.append(conversation_id)

    def last_message(self, conversation_id: str) -> str:
        self._maybe_fail("last_message")
        return "Which footer?"

    def profile_id(self) -> str:
        self._maybe_fail("profile_id")
        return "profile"

    def repository(self) -> str:
        return "me/hexrepo"

    def find(self, branch: str) -> str | None:
        self._maybe_fail("find")
        return self.pull_request

    def end_session(self, status: str = "finished") -> None:
        self.sessions = dict.fromkeys(self.sessions, status)


@pytest.fixture
def world() -> World:
    return World(tasks={"p1": Status.READY, "p2": Status.READY})


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "on").touch()
    return tmp_path


def run(world: World, folder: Path, now: datetime = NOW) -> None:
    """Each pass is a new process, so nothing is kept in memory."""
    services: Any = world
    store = Store(folder)
    host = "agents.example.com"
    Station(services, services, services, store, host, now).run_pass()


def run_check(world: World) -> bool:
    services: Any = world
    return check(services, services, services)


def status_of(world: World, page_id: str) -> Status:
    return world.tasks[page_id]


def test_starts_the_oldest_ready_task(world: World, folder: Path) -> None:
    run(world, folder)

    assert world.tasks == {"p1": Status.BUILDING, "p2": Status.READY}
    assert "Change the footer." in world.prompts[0]


def test_works_on_one_task_at_a_time(world: World, folder: Path) -> None:
    run(world, folder)
    run(world, folder)

    assert len(world.sessions) == 1


def test_links_the_pull_request_then_takes_the_next_task(
    world: World, folder: Path
) -> None:
    run(world, folder)
    world.end_session()
    world.pull_request = LINK

    run(world, folder)
    assert status_of(world, "p1") is Status.READY_FOR_YOU
    assert world.links["p1"] == LINK

    run(world, folder)
    assert status_of(world, "p2") is Status.BUILDING


def test_passes_on_what_the_agent_said_about_its_pull_request(
    world: World, folder: Path
) -> None:
    run(world, folder)
    world.end_session()
    world.pull_request = LINK

    run(world, folder)

    assert "Which footer?" in world.comments[0]
    assert "try again" not in world.comments[0]


def test_blocks_with_the_agents_question_when_there_is_no_pull_request(
    world: World, folder: Path
) -> None:
    run(world, folder)
    world.end_session()

    run(world, folder)

    assert status_of(world, "p1") is Status.BLOCKED
    assert "Which footer?" in world.comments[0]


def test_stops_a_task_that_runs_too_long(world: World, folder: Path) -> None:
    run(world, folder)
    run(world, folder, NOW + TIME_LIMIT)

    assert len(world.stopped) == 1
    assert status_of(world, "p1") is Status.BLOCKED


def test_keeps_trying_to_stop_before_saying_it_has(world: World, folder: Path) -> None:
    run(world, folder)
    world.fail = {"stop": ServiceError("OpenHands answered 500")}

    with pytest.raises(ServiceError):
        run(world, folder, NOW + TIME_LIMIT)
    assert status_of(world, "p1") is Status.BUILDING

    world.fail = {}
    run(world, folder, NOW + TIME_LIMIT)
    assert status_of(world, "p1") is Status.BLOCKED


@pytest.mark.parametrize("text", ["", None], ids=["empty", "unreadable"])
def test_blocks_a_task_it_cannot_read(
    world: World, folder: Path, text: str | None
) -> None:
    world.text = text

    run(world, folder)

    assert status_of(world, "p1") is Status.BLOCKED
    assert world.comments
    assert not world.sessions


def test_a_blocked_task_can_be_tried_again(world: World, folder: Path) -> None:
    run(world, folder)
    world.end_session("error")
    run(world, folder)
    world.tasks = {"p1": Status.READY}

    run(world, folder)

    assert len(world.sessions) == 2
    assert status_of(world, "p1") is Status.BUILDING


def test_stops_starting_tasks_at_the_daily_limit(world: World, folder: Path) -> None:
    world.tasks = {f"p{n}": Status.READY for n in range(MAX_TASKS_PER_DAY + 1)}
    world.pull_request = LINK
    for _ in range(2 * (MAX_TASKS_PER_DAY + 1)):
        run(world, folder)
        world.end_session()
    assert len(world.sessions) == MAX_TASKS_PER_DAY

    run(world, folder, NOW + timedelta(days=1))
    assert len(world.sessions) == MAX_TASKS_PER_DAY + 1


def test_pausing_finishes_the_current_task_but_starts_no_more(
    world: World, folder: Path
) -> None:
    run(world, folder)
    (folder / "on").unlink()
    world.end_session()
    world.pull_request = LINK

    run(world, folder)
    run(world, folder)

    assert world.tasks == {"p1": Status.READY_FOR_YOU, "p2": Status.READY}


@pytest.mark.parametrize("moment", ["before", "after"])
@pytest.mark.parametrize("step", ["update", "start"])
def test_a_crash_while_starting_never_makes_two_sessions(
    world: World, folder: Path, step: str, moment: str
) -> None:
    target = world.fail if moment == "before" else world.fail_after
    target[step] = Crash()
    with pytest.raises(Crash):
        run(world, folder)
    target.clear()

    run(world, folder)
    run(world, folder)

    assert len(world.sessions) == len(world.prompts) == 1
    assert world.tasks == {"p1": Status.BUILDING, "p2": Status.READY}


@pytest.mark.parametrize("failure", ["update", "find"])
def test_a_failure_while_delivering_is_tried_again(
    world: World, folder: Path, failure: str
) -> None:
    run(world, folder)
    world.end_session()
    world.pull_request = LINK
    world.fail = {failure: ServiceError("down")}
    with pytest.raises(ServiceError):
        run(world, folder)
    world.fail = {}

    run(world, folder)

    assert status_of(world, "p1") is Status.READY_FOR_YOU
    assert len(world.sessions) == 1


def test_a_deleted_session_is_not_started_again(world: World, folder: Path) -> None:
    run(world, folder)
    world.sessions = {}

    run(world, folder)

    assert status_of(world, "p1") is Status.BLOCKED
    assert not world.sessions


def test_a_page_deleted_mid_task_does_not_hold_up_the_next(
    world: World, folder: Path
) -> None:
    run(world, folder)
    world.end_session("error")
    world.fail = {"update": PageGone("gone")}
    run(world, folder)
    world.fail = {}

    run(world, folder)

    assert status_of(world, "p2") is Status.BUILDING


@pytest.mark.parametrize("failure", ["comment", "last_message"])
def test_a_missing_explanation_does_not_hold_up_the_next(
    world: World, folder: Path, failure: str, caplog: pytest.LogCaptureFixture
) -> None:
    run(world, folder)
    world.end_session("error")
    world.fail = {failure: ServiceError("Notion answered 403")}

    run(world, folder)
    assert status_of(world, "p1") is Status.BLOCKED
    assert "403" in caplog.text

    run(world, folder)
    assert status_of(world, "p2") is Status.BUILDING


def test_prompt_names_the_branch_and_the_limits() -> None:
    prompt = build_prompt("Footer", "Change it.", "agent/notion-1", "me/hexrepo")

    for expected in ("Footer", "Change it.", "agent/notion-1", "draft", "AGENTS.md"):
        assert expected in prompt
    assert "Never merge" in prompt


def test_check_changes_nothing(
    world: World, folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)

    assert run_check(world)
    assert "Task p1" in caplog.text
    assert world == World(tasks={"p1": Status.READY, "p2": Status.READY})


def test_check_reports_board_problems(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    world.board_problems = ("Add a column",)

    assert not run_check(world)
    assert "Add a column" in caplog.text


@pytest.mark.parametrize("error", [ServiceError("Notion answered 401"), KeyError("id")])
def test_reports_failures_without_a_traceback(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    def fail() -> bool:
        raise error

    assert run_safely(fail) == 1
    assert caplog.text
    assert "Traceback" not in caplog.text


def test_names_a_missing_setting(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("NOTION_TOKEN", raising=False)

    assert station_main.main([]) == 1
    assert "NOTION_TOKEN" in caplog.text


def test_each_secret_only_goes_to_its_own_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = {
        "NOTION_TOKEN": "notion-secret",
        "NOTION_DATABASE_ID": "db",
        "TASK_REPOSITORY": "hexrepo",
        "UI_HOST": "agents.example.com",
        "LOCAL_BACKEND_API_KEY": "openhands-secret",
        "STATE_DIRECTORY": str(tmp_path),
    }
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    (tmp_path / "on").touch()
    (tmp_path / "token").write_text("github-secret")
    monkeypatch.setattr(station_main, "TOKEN_PATH", tmp_path / "token")
    seen: dict[str, str] = {}

    def answer(request: httpx.Request) -> httpx.Response:
        headers = " ".join(request.headers.values())
        seen[request.url.host] = seen.get(request.url.host, "") + headers
        path = request.url.path
        title = {"type": "title", "title": [{"plain_text": "Footer"}]}
        answers: dict[str, Any] = {
            "/v1/databases/db": {"data_sources": [{"id": "ds"}]},
            "/v1/data_sources/ds/query": {
                "results": [{"id": "p1", "properties": {"Name": title}}]
            },
            "/v1/pages/p1/markdown": {
                "markdown": "Do it",
                "truncated": False,
                "unknown_block_ids": [],
            },
            "/installation/repositories": {
                "repositories": [{"full_name": "me/hexrepo"}]
            },
            "/api/agent-profiles": {"profiles": [{"name": "claude-code", "id": "x"}]},
        }
        return httpx.Response(200, json=answers.get(path, {}))

    real_client = httpx.Client

    def fake_client(**options: Any) -> httpx.Client:
        return real_client(transport=httpx.MockTransport(answer), **options)

    monkeypatch.setattr(httpx, "Client", fake_client)

    assert station_main.main([]) == 0
    assert Store(tmp_path).load().current is not None
    secrets = ("notion-secret", "openhands-secret", "github-secret")
    found = {host: [s for s in secrets if s in text] for host, text in seen.items()}
    assert found == {
        "api.notion.com": ["notion-secret"],
        "127.0.0.1": ["openhands-secret"],
        "api.github.com": ["github-secret"],
    }
