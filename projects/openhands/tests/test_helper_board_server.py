"""The task board's API, in front of the shared rules in harness_helper."""

import asyncio
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fake_notion import FakeNotion, id_of
from fastapi.testclient import TestClient

from harness_helper.adaptor.notion import NotionBoard
from harness_helper.domain.task_board import NOT_SET_UP, VIEW_GONE, VIEW_UNKNOWN, Json
from harness_helper.interactor import board_server
from harness_helper.interactor.board_api import BUSY, MAX_BODY, create_app

ORIGIN = "https://agents.example.com"
SETTINGS = {
    "NOTION_TOKEN": "secret-1",
    "NOTION_DATABASE_ID": "db",
    "NOTION_VIEW_ID": "view",
}


@pytest.fixture
def notion() -> FakeNotion:
    return FakeNotion()


@pytest.fixture
def tokens(notion: FakeNotion, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The token of every connection made to Notion."""
    used: list[str] = []

    def client(token: str, timeout: float) -> httpx.Client:
        used.append(token)
        return httpx.Client(transport=httpx.MockTransport(notion), base_url="http://x")

    board_server.board_for.cache_clear()
    monkeypatch.setattr(board_server, "notion_client", client)
    return used


@pytest.fixture
def folder(tmp_path: Path, tokens: list[str]) -> Path:
    for name, value in SETTINGS.items():
        (tmp_path / name).write_text(value)
    return tmp_path


def browser(folder: Path) -> TestClient:
    app = create_app(board_server.answerer(folder, folder, folder), ORIGIN)
    return TestClient(app, headers={"Origin": ORIGIN})


def ask(folder: Path, **request: Any) -> Any:
    response = browser(folder).post("/board-api/ask", json=request)
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize(
    ("headers", "name"),
    [
        ({"X-Forwarded-Email": "ben@example.com"}, "Ben"),
        # Never the address itself, because everyone who can open the task sees this
        ({"X-Forwarded-Email": "guest@example.com"}, "Someone"),
        # That word is only for a board that nobody else can use
        ({"X-Forwarded-Email": "sly@example.com"}, "Someone"),
        ({}, "Someone"),
    ],
)
def test_signs_a_reply_with_the_name_of_who_is_logged_in(
    notion: FakeNotion, folder: Path, headers: dict[str, str], name: str
) -> None:
    page = notion.add(1, "Blocked")
    request = {"do": "reply", "id": page, "text": "Use B", "after": None}

    response = browser(folder).post("/board-api/ask", json=request, headers=headers)

    assert response.json()["ok"]["messages"][0]["author"] == name
    signature = notion.comments[page][0]["display_name"]["resolved_name"]
    assert signature == f"{name} (board)"


def test_two_people_can_send_the_same_words(notion: FakeNotion, folder: Path) -> None:
    page = notion.add(1, "Blocked")
    request = {"do": "reply", "id": page, "text": "Yes", "after": None}

    def send(user: str) -> Any:
        headers = {"X-Forwarded-Email": f"{user}@example.com"}
        client = browser(folder)
        answer = client.post("/board-api/ask", json=request, headers=headers).json()
        return [message["author"] for message in answer["ok"]["messages"]]

    assert send("ana") == ["Ana"]
    assert send("ben") == ["Ana", "Ben"]
    # A second try is still the same reply, also if the name can't be found this time
    assert send("ben") == ["Ana", "Ben"]
    assert send("guest") == ["Ana", "Ben"]
    searches = [path for _, path, _ in notion.sent if path == "/v1/users"]
    assert len(searches) == 2 + 3 + 4  # Ana, Ben and the guest. Ben only once


def test_a_reply_is_sent_even_if_names_can_not_be_read(
    notion: FakeNotion, folder: Path
) -> None:
    page = notion.add(1, "Blocked")
    notion.fail("GET", "/v1/users", 403)
    request = {"do": "reply", "id": page, "text": "Use B", "after": None}
    headers = {"X-Forwarded-Email": "ben@example.com"}

    response = browser(folder).post("/board-api/ask", json=request, headers=headers)

    assert response.json()["ok"]["messages"][0]["author"] == "Someone"


def test_says_whether_the_service_is_on(notion: FakeNotion, folder: Path) -> None:
    assert ask(folder, do="list")["ok"]["isOn"] is False
    (folder / "on").touch()
    assert ask(folder, do="list")["ok"]["isOn"] is True


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://sandbox-1.example.com"},
        {"Origin": "null"},
        {"Origin": ""},
        {"Content-Type": "text/plain"},
        {"Content-Type": "application/x-www-form-urlencoded"},
    ],
)
def test_refuses_requests_from_other_sites(
    notion: FakeNotion, folder: Path, headers: dict[str, str]
) -> None:
    """A page in a sandbox could send one, and the browser adds the owner's login."""
    page = notion.add(1, "Backlog")
    body = f'{{"do": "move", "id": "{page}", "from": "Backlog", "to": "To Do"}}'

    response = browser(folder).post(
        "/board-api/ask",
        content=body,
        headers={"Content-Type": "application/json", **headers},
    )

    assert response.status_code == 403
    assert notion.sent == []
    assert "access-control-allow-origin" not in response.headers


def test_refuses_a_large_request_before_reading_it(folder: Path) -> None:
    """A page in a sandbox could fill the memory with a few of them."""

    async def send() -> list[Any]:
        async def never() -> Any:
            raise AssertionError("The body was read")

        answers: list[Any] = []

        async def keep(message: Any) -> None:
            answers.append(message)

        for headers in (
            {"origin": "https://sandbox-1.example.com", "content-length": "9"},
            {"origin": ORIGIN, "content-length": str(MAX_BODY + 1)},
            {"origin": ORIGIN},
        ):
            all_headers = {"content-type": "application/json", **headers}
            scope = {
                "type": "http",
                "method": "POST",
                "path": "/board-api/ask",
                "query_string": b"",
                "headers": [(k.encode(), v.encode()) for k, v in all_headers.items()],
            }
            await app(scope, never, keep)
        return [m["status"] for m in answers if m["type"] == "http.response.start"]

    app = create_app(board_server.answerer(folder, folder, folder), ORIGIN)

    assert asyncio.run(send()) == [403, 413, 411]


def test_a_stuck_change_does_not_hold_up_the_next_one_for_ever() -> None:
    is_stuck, release = threading.Event(), threading.Event()

    def answer(request: object, _: str) -> Json:
        is_stuck.set()
        release.wait(5)
        return {"ok": {}}

    app = create_app(answer, ORIGIN, max_wait=0.05)
    client = TestClient(app, headers={"Origin": ORIGIN})
    first = threading.Thread(
        target=client.post, args=("/board-api/ask",), kwargs={"json": {"do": "move"}}
    )
    first.start()
    is_stuck.wait(5)
    second = client.post("/board-api/ask", json={"do": "move"}).json()
    release.set()
    first.join()

    assert second == {"error": "unavailable", "message": BUSY}


def test_settings_it_may_not_read_are_not_a_crash(
    folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (folder / "NOTION_TOKEN").chmod(0)

    assert ask(folder, do="list")["message"] == NOT_SET_UP
    assert "PermissionError" in caplog.text


@pytest.mark.parametrize("missing", SETTINGS)
def test_runs_without_notion_settings(folder: Path, missing: str) -> None:
    (folder / missing).unlink()

    assert browser(folder).get("/board-api/health").status_code == 200
    answer = ask(folder, do="list")
    assert answer == {"error": "unavailable", "message": NOT_SET_UP}


def test_a_new_token_needs_no_restart(folder: Path, tokens: list[str]) -> None:
    client = browser(folder)
    client.post("/board-api/ask", json={"do": "list"})
    client.post("/board-api/ask", json={"do": "list"})
    (folder / "NOTION_TOKEN").write_text("secret-2\n")
    client.post("/board-api/ask", json={"do": "list"})

    assert tokens == ["secret-1", "secret-2"]


def test_a_reply_sent_twice_at_once_arrives_once(
    notion: FakeNotion, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A browser tries again while the first try is still on its way."""
    page = notion.add(1, "Blocked")
    both_looked = threading.Barrier(2)
    messages: Callable[..., Any] = NotionBoard.messages

    def look(board: NotionBoard, page_id: str) -> Any:
        found = messages(board, page_id)
        try:
            both_looked.wait(timeout=0.3)
        except threading.BrokenBarrierError:
            pass  # The second one had to wait, as it should
        return found

    monkeypatch.setattr(NotionBoard, "messages", look)
    request = {"do": "reply", "id": page, "text": "Use B", "after": None}
    app = create_app(board_server.answerer(folder, folder, folder), ORIGIN)

    def send() -> None:
        TestClient(app, headers={"Origin": ORIGIN}).post("/board-api/ask", json=request)

    threads = [threading.Thread(target=send) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(notion.comments[page]) == 1


def test_offers_no_pages_about_itself(folder: Path) -> None:
    client = browser(folder)
    paths = ("/docs", "/redoc", "/openapi.json", "/board-api/docs")

    assert {client.get(path).status_code for path in paths} == {404}


def test_a_broken_request_is_not_an_outage(folder: Path) -> None:
    answer = ask(folder, do="read", id=id_of(1)[:-1])

    assert answer["error"] == "invalid"


def test_settings_can_come_from_systemd(
    tmp_path: Path, tokens: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)

    assert "ok" in ask(tmp_path, do="list")
    assert tokens == ["secret-1"]


@pytest.mark.parametrize(
    ("environment", "expected"),
    [
        ({"LISTEN_FDS": "1"}, {"fd": 3}),
        ({}, {"host": "0.0.0.0", "port": 8010}),
    ],
    ids=["hetzner", "cluster"],
)
def test_opens_no_port_when_systemd_gives_it_a_socket(
    environment: dict[str, str], expected: dict[str, Any]
) -> None:
    assert board_server.listener(environment) == expected


def test_a_chosen_view_needs_no_restart(notion: FakeNotion, folder: Path) -> None:
    notion.add(1, "To Do", "old view")
    page = notion.add(2, "To Do", "new view", is_in_view=False)
    notion.views[id_of(7)] = ([page], "ds")
    link = f"https://www.notion.so/tasks?v={id_of(7)}"

    assert "old view" in str(ask(folder, do="list"))
    assert ask(folder, do="view", link=link) == {"ok": {}}
    answer = str(ask(folder, do="list"))
    assert "new view" in answer
    assert "old view" not in answer


def test_never_guesses_a_view(folder: Path) -> None:
    (folder / "view.json").write_text("half of i")

    assert ask(folder, do="list")["message"] == VIEW_UNKNOWN


@pytest.mark.parametrize("is_deleted", [True, False])
def test_choosing_a_view_repairs_the_board(
    notion: FakeNotion, folder: Path, is_deleted: bool
) -> None:
    page = notion.add(1, "To Do", "mine")
    notion.views[id_of(7)] = ([page], "ds")
    lost = {"view": id_of(8), "instead_of": "view"}  # Notion doesn't know it
    (folder / "view.json").write_text(json.dumps(lost) if is_deleted else "half")
    expected = VIEW_GONE if is_deleted else VIEW_UNKNOWN

    assert ask(folder, do="list")["message"] == expected
    link = f"https://www.notion.so/tasks?v={id_of(7)}"
    assert ask(folder, do="view", link=link) == {"ok": {}}
    assert "mine" in str(ask(folder, do="list"))


def test_a_new_setting_ends_an_older_choice(notion: FakeNotion, folder: Path) -> None:
    old = {"view": id_of(7), "instead_of": "an older setting"}
    (folder / "view.json").write_text(json.dumps(old))

    assert "ok" in ask(folder, do="list")
    assert not (folder / "view.json").exists()
