import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from notion_station.calls import NotFound, ServiceError, call
from notion_station.github import PullRequests
from notion_station.notion import Board, PageGone, Status
from notion_station.openhands import Agent
from notion_station.rules import Task

Handler = Callable[[httpx.Request], httpx.Response]
SCHEMA = {
    "Name": {"type": "title", "title": {}},
    "Status": {
        "type": "status",
        "status": {"options": [{"name": str(status)} for status in Status]},
    },
    "Pull request": {"type": "url", "url": {}},
    "Conversation": {"type": "url", "url": {}},
}


def client(handler: Handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x")


class FakeNotion:
    """Answers the few Notion requests the board makes, and records them."""

    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.sent: list[tuple[str, str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        path = request.url.path
        self.sent.append((request.method, path, body))
        if path == "/v1/databases/db":
            return httpx.Response(200, json={"data_sources": [{"id": "ds"}]})
        if path == "/v1/data_sources/ds":
            schema = self.answers.get("schema", SCHEMA)
            return httpx.Response(200, json={"properties": schema})
        if path == "/v1/data_sources/ds/query":
            assert request.url.params.get_list("filter_properties") == ["title"]
            pages = self.answers.get("pages", [])
            return httpx.Response(200, json={"results": pages})
        if path.endswith("/markdown"):
            return httpx.Response(200, json=self.answers["markdown"])
        if request.method == "PATCH":
            return httpx.Response(self.answers.get("patch", 200), json={})
        if path.startswith("/v1/pages/"):
            return httpx.Response(200, json=self.answers["page"])
        return httpx.Response(200, json={})


def board(notion: FakeNotion) -> Board:
    return Board(client(notion), "db")


@pytest.mark.parametrize("status", [401, 500, 529])
def test_errors_never_include_the_response_body(status: int) -> None:
    http = client(lambda _: httpx.Response(status, text="secret-token"))

    with pytest.raises(ServiceError) as error:
        call(http, "Notion", "GET", "/")

    assert str(error.value) == f"Notion answered {status}"


def test_unreachable_and_malformed_answers_are_service_errors() -> None:
    def refuse(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ServiceError, match="unreachable"):
        call(client(refuse), "Notion", "GET", "/")
    with pytest.raises(ServiceError, match="unexpected"):
        call(client(lambda _: httpx.Response(200, text="<")), "Notion", "GET", "/")


def test_lists_ready_tasks_oldest_first() -> None:
    title = {"type": "title", "title": [{"plain_text": "Fix "}, {"plain_text": "it"}]}
    notion = FakeNotion(pages=[{"id": "p1", "properties": {"Name": title}}])

    assert board(notion).ready_tasks() == (Task("p1", "Fix it"),)

    query = notion.sent[-1][2]
    assert query["filter"] == {"property": "Status", "status": {"equals": "Ready"}}
    assert query["sorts"] == [{"timestamp": "created_time", "direction": "ascending"}]


def test_reads_the_task_text() -> None:
    markdown = {"markdown": " Do it \n", "truncated": False, "unknown_block_ids": []}

    assert board(FakeNotion(markdown=markdown)).read("p1") == "Do it"


@pytest.mark.parametrize(
    "answer",
    [
        {"markdown": "Part", "truncated": True, "unknown_block_ids": []},
        {"markdown": "Part", "truncated": False, "unknown_block_ids": ["b"]},
    ],
)
def test_never_returns_part_of_a_task(answer: dict[str, Any]) -> None:
    assert board(FakeNotion(markdown=answer)).read("p1") is None


def test_updates_only_what_it_is_given() -> None:
    notion = FakeNotion()

    board(notion).update("p1", Status.BUILDING, conversation="https://c")
    board(notion).update("p1", Status.BLOCKED)

    first, second = (sent[2]["properties"] for sent in notion.sent)
    assert first == {
        "Status": {"status": {"name": "Building"}},
        "Conversation": {"url": "https://c"},
    }
    assert second == {"Status": {"status": {"name": "Blocked"}}}


@pytest.mark.parametrize(
    ("status", "page"),
    [(404, {}), (400, {"in_trash": True}), (400, {"is_archived": True})],
)
def test_notices_a_deleted_page(status: int, page: dict[str, bool]) -> None:
    with pytest.raises(PageGone):
        board(FakeNotion(patch=status, page=page)).update("p1", Status.BLOCKED)


def test_a_wrong_column_is_not_mistaken_for_a_deleted_page() -> None:
    notion = FakeNotion(patch=400, page={"in_trash": False, "is_archived": False})

    with pytest.raises(ServiceError, match="400"):
        board(notion).update("p1", Status.BLOCKED)


def test_long_comments_fit_notions_limit() -> None:
    notion = FakeNotion()

    board(notion).comment("p1", "x" * 5000)

    sent = notion.sent[-1][2]
    assert sent["parent"] == {"page_id": "p1"}
    assert len(sent["rich_text"][0]["text"]["content"]) == 2000


def test_a_correct_board_has_no_problems() -> None:
    assert board(FakeNotion()).problems() == ()


def test_names_what_is_wrong_with_the_board() -> None:
    schema = {
        "Name": SCHEMA["Name"],
        "Status": {"type": "status", "status": {"options": [{"name": "Ready"}]}},
        "Pull request": {"type": "rich_text", "rich_text": {}},
    }

    problems = "\n".join(board(FakeNotion(schema=schema)).problems())

    assert "Pull request" in problems
    assert "Conversation" in problems
    assert "Ready for you" in problems
    assert "Ready\n" not in problems


def test_starts_the_agent_chosen_in_openhands() -> None:
    sent: list[Any] = []

    def openhands(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"active_agent_profile_id": "profile"})
        sent.append(json.loads(request.content))
        return httpx.Response(201, json={})

    Agent(client(openhands)).start("c-1", "/home/agent/tasks/p1", "Do it")

    assert sent == [
        {
            "conversation_id": "c-1",
            "agent_profile_id": "profile",
            "workspace": {
                "kind": "LocalWorkspace",
                "working_dir": "/home/agent/tasks/p1",
            },
            "initial_message": {
                "role": "user",
                "content": [{"type": "text", "text": "Do it"}],
            },
        }
    ]


def test_does_not_start_without_an_agent() -> None:
    http = client(lambda _: httpx.Response(200, json={"active_agent_profile_id": None}))

    with pytest.raises(ServiceError, match="claude-login"):
        Agent(http).start("c-1", "/x", "Do it")


def test_reports_the_status_of_a_session() -> None:
    def openhands(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/conversations/c-1":
            return httpx.Response(200, json={"execution_status": "running"})
        return httpx.Response(404, json={})

    assert Agent(client(openhands)).status("c-1") == "running"
    assert Agent(client(openhands)).status("c-2") is None


def test_stops_at_once_instead_of_after_the_current_step() -> None:
    paths: list[str] = []

    def openhands(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"success": True})

    Agent(client(openhands)).stop("c-1")

    assert paths == ["/api/conversations/c-1/interrupt"]


def test_finds_the_open_pull_request_for_a_branch(tmp_path: Path) -> None:
    token = tmp_path / "token"
    token.write_text("one-hour")
    pulls = [{"html_url": "https://github.com/me/hexrepo/pull/9"}]

    def github(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer one-hour"
        if request.url.path == "/installation/repositories":
            names = [{"full_name": "me/other"}, {"full_name": "me/hexrepo"}]
            return httpx.Response(200, json={"repositories": names})
        assert request.url.path == "/repos/me/hexrepo/pulls"
        is_match = request.url.params["head"] == "me:agent/notion-1"
        assert request.url.params["state"] == "open"
        return httpx.Response(200, json=pulls if is_match else [])

    pull_requests = PullRequests(client(github), "hexrepo", token)

    assert pull_requests.find("agent/notion-1") == pulls[0]["html_url"]
    assert pull_requests.find("agent/notion-2") is None


def test_says_when_the_repository_or_token_is_missing(tmp_path: Path) -> None:
    http = client(lambda _: httpx.Response(200, json={"repositories": []}))
    token = tmp_path / "token"

    with pytest.raises(ServiceError, match="token"):
        PullRequests(http, "hexrepo", token).find("b")
    token.write_text("t")
    with pytest.raises(ServiceError, match="hexrepo"):
        PullRequests(http, "hexrepo", token).find("b")


def test_not_found_is_a_service_error() -> None:
    assert issubclass(NotFound, ServiceError)


def test_looks_past_the_first_page_of_repositories(tmp_path: Path) -> None:
    token = tmp_path / "token"
    token.write_text("t")
    names = [*(f"me/other-{n}" for n in range(100)), "me/hexrepo"]
    pages: list[int] = []

    def github(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        pages.append(page)
        found = names[(page - 1) * 100 : page * 100]
        body = {"repositories": [{"full_name": name} for name in found]}
        return httpx.Response(200, json=body)

    assert PullRequests(client(github), "hexrepo", token).repository() == "me/hexrepo"
    with pytest.raises(ServiceError, match="missing"):
        PullRequests(client(github), "missing", token).repository()
    assert pages == [1, 2, 1, 2]


@pytest.mark.parametrize("answer", [{}, [], {"response": None}])
def test_an_odd_last_message_is_a_service_error(answer: Any) -> None:
    http = client(lambda _: httpx.Response(200, json=answer))

    with pytest.raises(ServiceError, match="unexpected"):
        Agent(http).last_message("c-1")


def test_reads_the_last_message() -> None:
    http = client(lambda _: httpx.Response(200, json={"response": " Done. "}))

    assert Agent(http).last_message("c-1") == "Done."


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ('Done.\n<!-- suggestions: ["Open a PR"] -->\n', "Done."),
        ('<!-- suggestions: ["a"] -->', ""),
        ('A\n<!-- suggestions: ["a"] -->\nB\n<!-- suggestions: ["b"] -->', "A\nB"),
        ('Done. <!-- suggestions: ["a"] -->', "Done."),
        ("Kept <!-- a note -->", "Kept <!-- a note -->"),
    ],
)
def test_hidden_suggestions_stay_out_of_notion(response: str, expected: str) -> None:
    http = client(lambda _: httpx.Response(200, json={"response": response}))

    assert Agent(http).last_message("c1") == expected
