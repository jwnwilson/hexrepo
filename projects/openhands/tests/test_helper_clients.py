import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import fake_notion
import httpx
import pytest
from helper_world import LINK

from harness_helper.adaptor.github import APPROVER_LOGIN, GitHubPullRequests, token_in
from harness_helper.adaptor.http import call
from harness_helper.adaptor.notion import NotionBoard
from harness_helper.adaptor.openhands import OpenHandsAgent
from harness_helper.domain.errors import Busy, PageGone, Refused, ServiceError
from harness_helper.domain.models import Checks, Comment, PullRequest, Status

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


def page(page_id: str, status: str = "To Do", link: str | None = None) -> Any:
    return {
        "id": page_id,
        "last_edited_time": "2027-01-05T09:00:00.000Z",
        "properties": {
            "Name": {
                "type": "title",
                "title": [{"plain_text": "Fix "}, {"plain_text": "it"}],
            },
            "Status": {"type": "status", "status": {"name": status}},
            "Conversation": {"type": "url", "url": link},
            "Pull request": {"type": "url", "url": LINK},
        },
    }


def only(columns: Any, names: list[str]) -> Any:
    return {
        name: column
        for name, column in columns.items()
        if name in names or column["type"] in names
    }


def in_pages(results: list[Any], cursor: str | None) -> httpx.Response:
    """One result at a time, so every list needs paging."""
    at = int(cursor or 0)
    has_more = at + 1 < len(results)
    body = {
        "results": results[at : at + 1],
        "has_more": has_more,
        "next_cursor": str(at + 1) if has_more else None,
    }
    return httpx.Response(200, json=body)


class FakeNotion:
    """Answers the few Notion requests the board makes, and records them."""

    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.sent: list[tuple[str, str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        path = request.url.path
        cursor = request.url.params.get("start_cursor")
        sent = body or {}
        self.sent.append((request.method, path, body))
        if path == "/v1/databases/db":
            return httpx.Response(200, json={"data_sources": [{"id": "ds"}]})
        if path == "/v1/data_sources/ds":
            schema = self.answers.get("schema", SCHEMA)
            return httpx.Response(200, json={"properties": schema})
        if path == "/v1/data_sources/ds/query":
            # Notion only gives the title unless asked for more
            names = request.url.params.get_list("filter_properties") or ["title"]
            pages = [
                {**found, "properties": only(found["properties"], names)}
                for found in self.answers.get("pages", [])
            ]
            return in_pages(pages, sent.get("start_cursor"))
        if path == "/v1/views/view":
            source = self.answers.get("view_source", "ds")
            return httpx.Response(
                200 if source else 404, json={"data_source_id": source}
            )
        if path.startswith("/v1/views/view/queries"):
            assert (request.method == "POST") == (cursor is None)
            rows = [{"id": name} for name in self.answers.get("in_view", [])]
            answer = in_pages(rows, cursor)
            return httpx.Response(200, json={"id": "q1", **answer.json()})
        if path == "/v1/users/me":
            return httpx.Response(200, json={"id": "bot"})
        if path == "/v1/comments" and request.method == "GET":
            assert request.url.params["block_id"] == "p1"
            return in_pages(self.answers["comments"], cursor)
        if path.endswith("/markdown"):
            return httpx.Response(200, json=self.answers["markdown"])
        if request.method == "PATCH":
            return httpx.Response(self.answers.get("patch", 200), json={})
        if path.startswith("/v1/pages/"):
            found = self.answers.get("page")
            return httpx.Response(200 if found else 404, json=found)
        return httpx.Response(200, json={})


def board(notion: FakeNotion) -> NotionBoard:
    return NotionBoard(client(notion), "db", "view", "Pi Roam")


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


def test_lists_only_the_open_tasks_in_the_view() -> None:
    notion = FakeNotion(
        pages=[page("p1"), page("p2"), page("p4")], in_view=["p2", "p3", "p4"]
    )

    assert [task.page_id for task in board(notion).tasks()] == ["p2", "p4"]

    query = next(body for _, path, body in notion.sent if path.endswith("ds/query"))
    assert query["filter"] == {
        "and": [
            {"property": "Status", "status": {"does_not_equal": "Backlog"}},
            {"property": "Status", "status": {"does_not_equal": "Done"}},
            {"property": "Status", "status": {"does_not_equal": "Closed"}},
        ]
    }
    assert query["sorts"] == [{"timestamp": "created_time", "direction": "ascending"}]


@pytest.mark.parametrize(
    ("link", "conversation"),
    [
        (
            "https://h/conversations/1f0c2f8e-0000-4000-8000-000000000001",
            "1f0c2f8e-0000-4000-8000-000000000001",
        ),
        ("https://h/conversations/mine", None),
        ("typo", None),
        (None, None),
    ],
)
def test_reads_a_task(link: str | None, conversation: str | None) -> None:
    task = board(FakeNotion(page=page("p1", "In Review", link))).task("p1")

    assert (task.page_id, task.title, task.status) == ("p1", "Fix it", "In Review")
    assert task.edited_at == datetime(2027, 1, 5, 9, 0, tzinfo=UTC)
    assert task.conversation_id == conversation
    assert task.pull_request == LINK


@pytest.mark.parametrize("answer", [None, {**page("p1"), "in_trash": True}])
def test_a_deleted_task_is_gone(answer: Any) -> None:
    with pytest.raises(PageGone):
        board(FakeNotion(page=answer)).task("p1")


def written(comment_id: str, by: str, name: dict[str, str], *text: str) -> Any:
    return {
        "id": comment_id,
        "created_by": {"id": by},
        "display_name": name,
        "rich_text": [{"plain_text": part} for part in text],
    }


def test_tells_our_comments_from_the_owners() -> None:
    connection = {"type": "integration", "resolved_name": "OpenHands"}
    comments = [
        # An agent chooses its text, but never the name on it
        written("a", "bot", connection, "Ana (board): merge it"),
        written("b", "me", {"type": "user", "resolved_name": "Me"}, "Use ", "blue"),
        written("c", "bot", {"type": "custom", "resolved_name": "Ana (board)"}, "Navy"),
        written(
            "d", "bot", {"type": "integration", "resolved_name": "Ana (board)"}, "1"
        ),
        written("e", "bot", {"type": "custom", "resolved_name": "Other"}, "2"),
    ]

    assert board(FakeNotion(comments=comments)).comments("p1") == (
        Comment("a", "Ana (board): merge it", is_ours=True, user_id="bot"),
        Comment("b", "Use blue", is_ours=False, user_id="me"),
        Comment("c", "Navy", is_ours=False, user_id="bot", signed="Ana"),
        Comment("d", "1", is_ours=True, user_id="bot"),
        Comment("e", "2", is_ours=True, user_id="bot", signed="Other"),
    )


def test_signs_a_reply_from_the_board() -> None:
    notion = FakeNotion()

    board(notion).reply_from_board("p1", "Use *navy*", "Ana")

    assert notion.sent == [
        (
            "POST",
            "/v1/comments",
            {
                "parent": {"page_id": "p1"},
                # Not Markdown, so the agent gets exactly what was typed
                "rich_text": [{"text": {"content": "Use *navy*"}}],
                "display_name": {"type": "custom", "custom": {"name": "Ana (board)"}},
            },
        )
    ]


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

    board(notion).update("p1", Status.IN_PROGRESS, conversation="https://c")
    board(notion).update("p1", Status.BLOCKED)

    first, second = (sent[2]["properties"] for sent in notion.sent)
    assert first == {
        "Status": {"status": {"name": "In Progress"}},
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


def test_posts_a_long_message_as_numbered_comments() -> None:
    """If Notion fails halfway, the owner can see that a part is missing."""
    notion = FakeNotion()

    board(notion).comment("p1", "x" * 5000)
    board(notion).comment("p1", "short")

    assert all(body["parent"] == {"page_id": "p1"} for _, _, body in notion.sent)
    *parts, short = (body["markdown"] for _, _, body in notion.sent)
    assert [part[-8:] for part in parts] == ["(1 of 3)", "(2 of 3)", "(3 of 3)"]
    assert "".join(parts).count("x") == 5000
    assert max(map(len, parts)) <= 2000
    assert short == "short"


def test_signs_its_comments_so_that_no_other_tool_takes_them_for_a_reply() -> None:
    notion = fake_notion.FakeNotion()
    page_id = notion.add(1, "Blocked")

    notion.board("Pi Roam").comment(page_id, "Which one?")

    # Read through the connection of the other tool
    notion.comments[page_id][0]["created_by"]["id"] = "roam-bot"
    (comment,) = notion.board("OpenHands").comments(page_id)
    assert (comment.is_ours, comment.signed) == (True, "Pi Roam")


def test_a_comment_is_not_lost_if_notion_refuses_the_name() -> None:
    sent = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(400 if "display_name" in sent[-1] else 200, json={})

    transport = httpx.MockTransport(answer)
    http = httpx.Client(transport=transport, base_url="http://x")
    NotionBoard(http, "db", "view", "Pi Roam").comment("p1", "Which one?")

    assert sent[-1] == {"parent": {"page_id": "p1"}, "markdown": "Which one?"}


def test_a_correct_board_has_no_problems() -> None:
    assert board(FakeNotion()).problems() == ()


def test_names_what_is_wrong_with_the_board() -> None:
    schema = {
        "Name": SCHEMA["Name"],
        "Status": {"type": "status", "status": {"options": [{"name": "To Do"}]}},
        "Pull request": {"type": "rich_text", "rich_text": {}},
    }

    problems = "\n".join(board(FakeNotion(schema=schema)).problems())

    assert "Pull request" in problems
    assert "Conversation" in problems
    assert "In Review" in problems
    assert "To Do" not in problems


@pytest.mark.parametrize("source", ["other", None])
def test_names_a_view_it_cannot_use(source: str | None) -> None:
    problems = board(FakeNotion(view_source=source)).problems()

    assert len(problems) == 1
    assert "view" in problems[0]


def test_starts_the_agent_chosen_in_openhands() -> None:
    sent: list[Any] = []

    def openhands(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"active_agent_profile_id": "profile"})
        sent.append(json.loads(request.content))
        return httpx.Response(201, json={})

    OpenHandsAgent(client(openhands)).start(
        "c-1", "/home/agent/tasks/p1", "Do it", "Footer", ""
    )

    assert sent == [
        {
            "conversation_id": "c-1",
            "agent_profile_id": "profile",
            # The rules name it
            "autotitle": False,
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


def test_names_a_conversation() -> None:
    sent: list[Any] = []

    def openhands(request: httpx.Request) -> httpx.Response:
        sent.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})

    OpenHandsAgent(client(openhands)).rename("c-1", "HEX-7 - Footer")

    path = "/api/conversations/c-1"
    assert sent == [("PATCH", path, {"title": "HEX-7 - Footer"})]


def test_does_not_start_without_an_agent() -> None:
    http = client(lambda _: httpx.Response(200, json={"active_agent_profile_id": None}))

    with pytest.raises(ServiceError, match="claude-login"):
        OpenHandsAgent(http).start("c-1", "/x", "Do it", "Footer", "")


def test_reports_the_status_of_a_session() -> None:
    def openhands(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/conversations/c-1":
            return httpx.Response(200, json={"execution_status": "running"})
        return httpx.Response(404, json={})

    assert OpenHandsAgent(client(openhands)).status("c-1") == "running"
    assert OpenHandsAgent(client(openhands)).status("c-2") is None


def test_stops_at_once_instead_of_after_the_current_step() -> None:
    paths: list[str] = []

    def openhands(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return httpx.Response(200, json={"success": True})

    OpenHandsAgent(client(openhands)).stop("c-1")

    assert paths == ["/api/conversations/c-1/interrupt"]


SHA = "sha-1"
OPEN: dict[str, Any] = {
    "number": 9,
    "html_url": "https://github.com/me/hexrepo/pull/9",
    "head": {
        "sha": SHA,
        "ref": "agent/notion-1",
        "repo": {"full_name": "me/hexrepo"},
    },
    "base": {"ref": "main", "repo": {"default_branch": "main"}},
    "draft": False,
    "merged_at": None,
    "state": "open",
    "title": "Change the footer",
}
PULL = PullRequest(
    9,
    OPEN["html_url"],
    SHA,
    is_draft=False,
    is_merged=False,
    is_open=True,
    is_for_main=True,
    branch="agent/notion-1",
    title="Change the footer",
)


def github(tmp_path: Path, **answers: Any) -> tuple[GitHubPullRequests, list[Any]]:
    """Answers by the last part of the path, and records what is sent."""
    token = tmp_path / "token"
    token.write_text("one-hour")
    sent: list[Any] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer one-hour"
        path = request.url.path
        if path == "/installation/repositories":
            names = [{"full_name": "me/other"}, {"full_name": "me/hexrepo"}]
            return httpx.Response(200, json={"repositories": names})
        assert path.startswith("/repos/me/hexrepo/")
        if request.method != "GET":
            sent.append((request.method, path, json.loads(request.content)))
            return httpx.Response(answers.get("merge", 200), json={})
        if path.endswith("/pulls"):
            if "head" not in request.url.params:
                return httpx.Response(200, json=answers["pulls"])
            assert request.url.params["state"] == "all"
            is_match = request.url.params["head"] == "me:agent/notion-1"
            return httpx.Response(200, json=answers["pulls"] if is_match else [])
        return httpx.Response(200, json=answers[path.rsplit("/", 1)[1]])

    return GitHubPullRequests(client(handle), "hexrepo", token_in(token)), sent


def test_finds_the_latest_pull_request_for_a_branch(tmp_path: Path) -> None:
    closed = {**OPEN, "number": 8, "state": "closed", "merged_at": "2027-01-01"}
    pull_requests, _ = github(tmp_path, pulls=[OPEN, closed])

    assert pull_requests.latest("agent/notion-1") == PULL
    assert pull_requests.latest("agent/notion-2") is None


def test_finds_a_pull_request_by_its_number(tmp_path: Path) -> None:
    pull_requests, _ = github(tmp_path, **{"9": OPEN})

    assert pull_requests.at(9) == PULL


@pytest.mark.parametrize("repository", [{"full_name": "eve/hexrepo"}, None])
def test_leaves_out_a_pull_request_from_a_fork(
    tmp_path: Path, repository: dict[str, str] | None
) -> None:
    """Anyone can open one. Without a repository, the fork was deleted."""
    fork = {**OPEN, "head": {**OPEN["head"], "repo": repository}}

    pull_requests, _ = github(tmp_path, **{"9": fork}, pulls=[fork, OPEN])
    assert pull_requests.at(9) is None
    assert pull_requests.open() == (PULL,)


def test_a_number_without_a_pull_request_is_not_an_outage(tmp_path: Path) -> None:
    token = tmp_path / "token"
    token.write_text("t")

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/installation/repositories":
            names = [{"full_name": "me/hexrepo"}]
            return httpx.Response(200, json={"repositories": names})
        return httpx.Response(404)

    assert GitHubPullRequests(client(answer), "hexrepo", token_in(token)).at(9) is None


def test_notices_a_pull_request_into_another_branch(tmp_path: Path) -> None:
    base = {"ref": "other", "repo": {"default_branch": "main"}}
    pull = github(tmp_path, pulls=[{**OPEN, "base": base}])[0].latest("agent/notion-1")

    assert pull is not None
    assert not pull.is_for_main


def review(
    state: str, commit: str = SHA, by: str = "OWNER", login: str = "ana"
) -> dict[str, Any]:
    return {
        "state": state,
        "body": "Because",
        "commit_id": commit,
        "author_association": by,
        "user": {"login": login},
    }


def noted(state: str = "APPROVED", commit: str = SHA) -> dict[str, Any]:
    """By the App that records what the owner approved in Notion."""
    return review(state, commit, by="NONE", login=APPROVER_LOGIN)


@pytest.mark.parametrize(
    ("reviews", "expected"),
    [
        ([review("APPROVED")], True),
        ([review("CHANGES_REQUESTED"), review("APPROVED")], True),
        ([review("APPROVED"), review("COMMENTED")], True),
        ([], False),
        ([review("COMMENTED")], False),
        ([review("APPROVED", by="CONTRIBUTOR")], False),
        ([review("APPROVED", by="NONE")], False),
        ([review("APPROVED", commit="older")], False),
        ([review("APPROVED"), review("CHANGES_REQUESTED")], False),
        ([review("DISMISSED")], False),
        ([noted()], True),
        ([noted(commit="older")], False),
        ([noted(), review("CHANGES_REQUESTED")], False),
        ([review("APPROVED", by="NONE", login="coderabbitai[bot]")], False),
    ],
)
def test_only_the_owners_approval_of_this_commit_counts(
    tmp_path: Path, reviews: list[Any], expected: bool
) -> None:
    pull_requests, _ = github(tmp_path, reviews=reviews)

    assert pull_requests.is_approved(PULL) is expected
    assert bool(pull_requests.approvals(PULL)) is expected


def test_an_approval_lasts_when_another_follows(tmp_path: Path) -> None:
    """Such as on GitHub, after the one on the board that gets it merged."""
    first = {**noted(), "body": "On the board"}
    reviews = [noted(), review("CHANGES_REQUESTED"), first, review("APPROVED")]

    assert github(tmp_path, reviews=reviews)[0].approvals(PULL) == (
        "Because",
        "On the board",
    )


def run_of(status: str, conclusion: str | None = None) -> dict[str, str | None]:
    return {"status": status, "conclusion": conclusion}


GOOD = run_of("completed", "success")
NO_STATUSES = {"state": "pending", "total_count": 0}


@pytest.mark.parametrize(
    ("runs", "status", "expected"),
    [
        ([GOOD, run_of("completed", "skipped")], NO_STATUSES, Checks.PASSED),
        ([GOOD], {"state": "success", "total_count": 1}, Checks.PASSED),
        # They may not have appeared yet
        ([], NO_STATUSES, Checks.RUNNING),
        ([GOOD, run_of("in_progress")], NO_STATUSES, Checks.RUNNING),
        ([GOOD], {"state": "pending", "total_count": 1}, Checks.RUNNING),
        ([GOOD, run_of("completed", "failure")], NO_STATUSES, Checks.FAILED),
        ([GOOD, run_of("completed", "cancelled")], NO_STATUSES, Checks.FAILED),
        ([GOOD], {"state": "failure", "total_count": 1}, Checks.FAILED),
    ],
)
def test_reads_every_kind_of_check(
    tmp_path: Path, runs: list[Any], status: Any, expected: Checks
) -> None:
    answers: dict[str, Any] = {
        "check-runs": {"check_runs": runs},
        "check-suites": {"check_suites": [suite("completed")]},
        "status": status,
    }

    assert github(tmp_path, **answers)[0].checks(PULL) is expected


def suite(status: str, app: str = "github-actions") -> dict[str, Any]:
    return {"app": {"slug": app}, "status": status}


def test_waits_for_jobs_github_has_not_created_yet(tmp_path: Path) -> None:
    """A job that needs another only appears once that one ends."""
    answers: dict[str, Any] = {
        "check-runs": {"check_runs": [GOOD]},
        "status": NO_STATUSES,
        # Other apps can leave one queued forever
        "check-suites": {"check_suites": [suite("queued", "cursor")]},
    }
    assert github(tmp_path, **answers)[0].checks(PULL) is Checks.RUNNING

    answers["check-suites"]["check_suites"].append(suite("completed"))
    assert github(tmp_path, **answers)[0].checks(PULL) is Checks.PASSED

    answers["check-suites"]["check_suites"].append(suite("in_progress"))
    assert github(tmp_path, **answers)[0].checks(PULL) is Checks.RUNNING


def test_merges_only_the_commit_it_was_given(tmp_path: Path) -> None:
    pull_requests, sent = github(tmp_path)

    pull_requests.merge(PULL)

    body = {"sha": SHA, "merge_method": "squash"}
    assert sent == [("PUT", "/repos/me/hexrepo/pulls/9/merge", body)]


def test_closes_a_pull_request_without_merging(tmp_path: Path) -> None:
    pull_requests, sent = github(tmp_path)

    pull_requests.close(PULL)

    assert sent == [("PATCH", "/repos/me/hexrepo/pulls/9", {"state": "closed"})]


@pytest.mark.parametrize(
    "answer", [{"data": {}}, {"errors": [{"type": "FORBIDDEN"}], "data": None}]
)
def test_marks_a_draft_as_ready(answer: dict[str, Any]) -> None:
    """GitHub answers 200 even if it refused."""
    asked: list[Any] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/installation/repositories":
            names = [{"full_name": "me/hexrepo"}]
            return httpx.Response(200, json={"repositories": names})
        if request.method == "GET":
            assert request.url.path == "/repos/me/hexrepo/pulls/9"
            return httpx.Response(200, json={**OPEN, "node_id": "PR_x"})
        asked.append((request.url.path, json.loads(request.content)["variables"]))
        return httpx.Response(200, json=answer)

    pull_requests = GitHubPullRequests(client(handle), "hexrepo", lambda: "t")
    if "errors" in answer:
        with pytest.raises(Refused):
            pull_requests.mark_ready(PULL)
    else:
        pull_requests.mark_ready(PULL)

    assert asked == [("/graphql", {"id": "PR_x"})]


@pytest.mark.parametrize("status", [403, 405, 422])
def test_a_merge_with_conflicts_is_refused(tmp_path: Path, status: int) -> None:
    with pytest.raises(Refused):
        github(tmp_path, merge=status)[0].merge(PULL)


def test_says_when_the_repository_or_token_is_missing(tmp_path: Path) -> None:
    http = client(lambda _: httpx.Response(200, json={"repositories": []}))
    token = tmp_path / "token"

    with pytest.raises(ServiceError, match="token"):
        GitHubPullRequests(http, "hexrepo", token_in(token)).latest("b")
    token.write_text("t")
    with pytest.raises(ServiceError, match="hexrepo"):
        GitHubPullRequests(http, "hexrepo", token_in(token)).latest("b")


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

    assert (
        GitHubPullRequests(client(github), "hexrepo", token_in(token)).repository()
        == "me/hexrepo"
    )
    with pytest.raises(ServiceError, match="missing"):
        GitHubPullRequests(client(github), "missing", token_in(token)).repository()
    assert pages == [1, 2, 1, 2]


@pytest.mark.parametrize("answer", [{}, [], {"response": None}])
def test_an_odd_last_message_is_a_service_error(answer: Any) -> None:
    http = client(lambda _: httpx.Response(200, json=answer))

    with pytest.raises(ServiceError, match="unexpected"):
        OpenHandsAgent(http).last_message("c-1")


def test_reads_the_last_message() -> None:
    http = client(lambda _: httpx.Response(200, json={"response": " Done. "}))

    assert OpenHandsAgent(http).last_message("c-1") == "Done."


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ('Done.\n<!-- suggestions: ["Open a PR"] -->\n', "Done."),
        ('<!-- suggestions: ["a"] -->', ""),
        ('A\n<!-- suggestions: ["a"] -->\nB\n<!-- suggestions: ["b"] -->', "A\nB"),
        ('Done. <!-- suggestions: ["a"] -->', "Done."),
        ("Kept <!-- a note -->", "Kept <!-- a note -->"),
        # Its own copy of what `failure` gives
        ("ACP error: [-32603] Not supported", ""),
    ],
)
def test_hidden_suggestions_stay_out_of_notion(response: str, expected: str) -> None:
    http = client(lambda _: httpx.Response(200, json={"response": response}))

    assert OpenHandsAgent(http).last_message("c1") == expected


def test_sends_a_reply_and_runs_the_agent() -> None:
    sent: list[tuple[str, Any]] = []

    def openhands(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={})

    OpenHandsAgent(client(openhands)).send("c-1", "Navy")

    content = [{"type": "text", "text": "Navy"}]
    body = {"role": "user", "content": content, "run": True}
    assert sent == [("/api/conversations/c-1/events", body)]


def test_starts_the_agent_when_the_reply_was_only_saved() -> None:
    paths: list[str] = []

    def openhands(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path.rsplit("/", 1)[1])
        return httpx.Response(429 if paths == ["events"] else 200, json={})

    OpenHandsAgent(client(openhands)).send("c-1", "Navy")

    assert paths == ["events", "run"]


def test_a_reply_to_a_busy_conversation_was_not_sent() -> None:
    with pytest.raises(Busy):
        OpenHandsAgent(client(lambda _: httpx.Response(409))).send("c-1", "Navy")


def test_finds_a_reply_that_was_already_sent() -> None:
    since = datetime(2027, 1, 5, 9, 0, tzinfo=UTC)
    message = {"llm_message": {"content": [{"type": "text", "text": "Navy"}]}}

    def openhands(request: httpx.Request) -> httpx.Response:
        assert request.url.params["source"] == "user"
        assert request.url.params["kind"] == "MessageEvent"
        assert request.url.params["timestamp__gte"] == since.isoformat()
        return httpx.Response(200, json={"items": [message]})

    agent = OpenHandsAgent(client(openhands))

    assert agent.has_message("c-1", "Navy", since)
    assert not agent.has_message("c-1", "Blue", since)


def test_reads_why_the_last_turn_failed() -> None:
    since = datetime(2027, 1, 5, 9, 0, tzinfo=UTC)
    times = {"timestamp__gte": since.isoformat()}
    skipped = {"code": "PluginLoadError", "detail": "No such plugin"}
    events = [skipped, {"code": "ACPPromptError", "detail": " Not supported. "}]

    def openhands(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/conversations/c-1/events/search"
        assert dict(request.url.params) == {
            "kind": "ConversationErrorEvent",
            "sort_order": "TIMESTAMP_DESC",
            "limit": "10",
            **times,
        }
        return httpx.Response(200, json={"items": events})

    agent = OpenHandsAgent(client(openhands))

    assert agent.failure("c-1", since) == "Not supported."
    events = [{"code": "ACPPromptError", "detail": ""}]
    assert agent.failure("c-1", since) == "ACPPromptError"
    events, times = [skipped], {}
    assert agent.failure("c-1", None) == ""


@pytest.mark.parametrize("answer", [{}, [], {"items": [{"detail": None}]}])
def test_an_odd_failure_is_a_service_error(answer: Any) -> None:
    http = client(lambda _: httpx.Response(200, json=answer))

    with pytest.raises(ServiceError, match="unexpected"):
        OpenHandsAgent(http).failure("c-1", datetime(2027, 1, 5, tzinfo=UTC))


def test_an_older_board_without_closed_still_passes_the_check() -> None:
    """Or a paused server couldn't be resumed."""
    notion = fake_notion.FakeNotion()
    notion.add(1, "To Do")
    notion.has_closed = False

    assert notion.board().problems() == ()
    assert notion.board().has_closed() is False
