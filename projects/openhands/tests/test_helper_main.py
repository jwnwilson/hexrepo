import logging
import subprocess
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any

import httpx
import pytest
from fake_notion import FakeNotion
from helper_world import NOW, TOOL, World

from harness_helper.adaptor.files import FileStore
from harness_helper.adaptor.github import GitHubPullRequests, token_in
from harness_helper.domain.errors import ServiceError, StateError
from harness_helper.domain.models import Status
from harness_helper.domain.prompts import first_message
from harness_helper.interactor import openhands
from harness_helper.interactor.connections import check, run_all, run_safely
from harness_helper.interactor.openhands import Services


def run_check(world: World) -> bool:
    services: Any = world
    return check(services, services, TOOL, lambda: None)


class FixedClock(datetime):
    @classmethod
    def now(cls, tz: tzinfo | None = None) -> "FixedClock":
        return cls.fromtimestamp(NOW.timestamp(), tz)


def test_the_first_message_has_the_task_and_the_rules() -> None:
    message = first_message(
        "Footer",
        "Change it.",
        (('Ana "B" <x>', "Keep links"),),
        "agent/notion-1",
        "me/hexrepo",
    )

    for expected in (
        "Footer",
        "Change it.",
        '<comment from="Ana &quot;B&quot; &lt;x&gt;">\nKeep links',
        "agent/notion-1",
    ):
        assert expected in message
    for rule in ("AGENTS.md", "code-workflow/SKILL.md", "Never merge", "public"):
        assert rule in message
    assert "each one that matches the task" in message


@pytest.mark.parametrize("is_repository_already", [True, False])
def test_the_message_gets_the_repository_into_the_folder_itself(
    tmp_path: Path, is_repository_already: bool
) -> None:
    """In a folder inside it, Pi Roam doesn't find the repository's skills."""
    source, folder = tmp_path / "source", tmp_path / "task"
    folder.mkdir()
    git = ["git", "-c", "user.name=a", "-c", "user.email=a@example.com"]
    subprocess.run([*git, "init", "-q", "-b", "main", source], check=True)
    (source / "AGENTS.md").write_text("Rules")
    subprocess.run([*git, "add", "."], cwd=source, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "First"], cwd=source, check=True)
    if is_repository_already:  # OpenHands may do this before the agent starts
        subprocess.run([*git, "init", "-q"], cwd=folder, check=True)
    message = first_message("Footer", "Change it.", (), "agent/notion-1", "me/hexrepo")
    command = message.split("`")[1].replace(
        "https://github.com/me/hexrepo", str(source)
    )

    subprocess.run(["bash", "-c", command], cwd=folder, check=True)

    assert (folder / "AGENTS.md").read_text() == "Rules"


def test_check_changes_nothing(world: World, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    world.add("p3", Status.IN_REVIEW)

    assert run_check(world)
    assert "Task p1" in caplog.text
    assert "Waiting for you: 1" in caplog.text
    assert world.status_of("p1") == Status.TO_DO
    assert not world.messages


@pytest.mark.parametrize("can_read_names", [True, False])
def test_check_says_how_to_show_names(
    world: World, caplog: pytest.LogCaptureFixture, can_read_names: bool
) -> None:
    caplog.set_level(logging.INFO)
    world.can_read_names = can_read_names

    assert run_check(world)
    assert ("Someone" in caplog.text) is not can_read_names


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
    monkeypatch.setenv("NOTION_VIEW_ID", "view")
    monkeypatch.delenv("NOTION_TOKEN", raising=False)

    assert openhands.main([]) == 1
    assert "NOTION_TOKEN" in caplog.text


def test_each_secret_only_goes_to_its_own_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = {
        "NOTION_TOKEN": "notion-secret",
        "NOTION_DATABASE_ID": "db",
        "NOTION_VIEW_ID": "view",
        "TASK_REPOSITORY": "hexrepo",
        "UI_HOST": "agents.example.com",
        "LOCAL_BACKEND_API_KEY": "openhands-secret",
        "STATE_DIRECTORY": str(tmp_path),
    }
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    (tmp_path / "on").touch()
    (tmp_path / "token").write_text("github-secret")
    monkeypatch.setattr(openhands, "TOKEN_PATH", tmp_path / "token")
    monkeypatch.setattr(openhands, "datetime", FixedClock)
    seen: dict[str, str] = {}

    def answer(request: httpx.Request) -> httpx.Response:
        headers = " ".join(request.headers.values())
        seen[request.url.host] = seen.get(request.url.host, "") + headers
        path = request.url.path
        page = {
            "id": "p1",
            "last_edited_time": "2027-01-01T00:00:00.000Z",
            "properties": {
                "Name": {"type": "title", "title": [{"plain_text": "Footer"}]},
                "Status": {"type": "status", "status": {"name": "To Do"}},
                "Conversation": {"type": "url", "url": None},
                "Pull request": {"type": "url", "url": None},
            },
        }
        answers: dict[str, Any] = {
            "/v1/databases/db": {"data_sources": [{"id": "ds"}]},
            "/v1/data_sources/ds": {"properties": {}},
            "/v1/data_sources/ds/query": {"results": [page], "has_more": False},
            "/v1/views/view/queries": {
                "id": "q",
                "results": [{"id": "p1"}],
                "has_more": False,
            },
            "/v1/comments": {"results": [], "has_more": False},
            "/v1/pages/p1/markdown": {
                "markdown": "Do it",
                "truncated": False,
                "unknown_block_ids": [],
            },
            "/installation/repositories": {
                "repositories": [{"full_name": "me/hexrepo"}]
            },
            "/api/agent-profiles": {"active_agent_profile_id": "x"},
        }
        return httpx.Response(200, json=answers.get(path, {}))

    real_client = httpx.Client

    def fake_client(**options: Any) -> httpx.Client:
        return real_client(transport=httpx.MockTransport(answer), **options)

    monkeypatch.setattr(httpx, "Client", fake_client)

    assert openhands.main([]) == 0
    assert FileStore(tmp_path).load().current is not None
    secrets = ("notion-secret", "openhands-secret", "github-secret")
    found = {host: [s for s in secrets if s in text] for host, text in seen.items()}
    assert found == {
        "api.notion.com": ["notion-secret"],
        "127.0.0.1": ["openhands-secret"],
        "api.github.com": ["github-secret"],
    }


@pytest.mark.parametrize(
    ("url", "expected"),
    [(None, "http://127.0.0.1:8000"), ("http://canvas:8000", "http://canvas:8000")],
    ids=["beside OpenHands", "in a pod of its own"],
)
def test_it_asks_openhands_by_the_name_that_openhands_accepts(
    monkeypatch: pytest.MonkeyPatch, url: str | None, expected: str
) -> None:
    """OpenHands refuses every name but its public one and its own machine's."""
    monkeypatch.setenv("LOCAL_BACKEND_API_KEY", "key")
    monkeypatch.setenv("UI_HOST", "agents.example.com")
    monkeypatch.delenv("OPENHANDS_URL", raising=False)
    if url:
        monkeypatch.setenv("OPENHANDS_URL", url)

    with openhands._openhands() as client:
        request = client.build_request("GET", "/api/conversations/x")

    assert str(request.url) == f"{expected}/api/conversations/x"
    assert request.headers["Host"] == "agents.example.com"


def test_a_job_that_fails_does_not_stop_the_next(
    caplog: pytest.LogCaptureFixture,
) -> None:
    done: list[str] = []

    def fail() -> None:
        raise ServiceError("GitHub answered 502")

    assert not run_all((fail, lambda: done.append("tasks")))
    assert run_all((lambda: done.append("again"),))

    assert done == ["tasks", "again"]
    assert "502" in caplog.text


def services_for(notion: FakeNotion, github: httpx.Client, folder: Path) -> Services:
    (folder / "token").write_text("t")
    pulls = GitHubPullRequests(github, "hexrepo", token_in(folder / "token"))
    return Services(notion.board(), pulls, github, github)


@pytest.mark.parametrize("folder", [None, "not-there"])
def test_only_the_server_told_to_answers_approvals(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, folder: str | None
) -> None:
    """Hetzner also runs this, and two servers would each answer."""
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("NOTION_VIEW_ID", "view")
    # Only the tasks need the view, so this must not stop the approvals
    (tmp_path / "view.json").write_text("damaged")
    monkeypatch.delenv("APPROVER_FOLDER", raising=False)
    if folder:
        monkeypatch.setenv("APPROVER_FOLDER", str(tmp_path / folder))
    notion = FakeNotion()
    page = notion.add(1, "In Review")
    notion.say(page, "approve", by="ana")

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/installation/repositories":
            found = {"repositories": [{"full_name": "me/hexrepo"}]}
            return httpx.Response(200, json=found)
        return httpx.Response(200, json=[])

    github = httpx.Client(
        transport=httpx.MockTransport(answer), base_url="https://api.github.com"
    )
    approvals, tasks = openhands.jobs(services_for(notion, github, tmp_path))
    approvals()
    with pytest.raises(StateError):
        tasks()

    answers = notion.comments[page][1:]
    assert len(answers) == (1 if folder else 0)
    assert (tmp_path / "approvals.json").exists() == bool(folder)
