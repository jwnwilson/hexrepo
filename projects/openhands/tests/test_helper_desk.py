"""The Approve button: what it offers, and what it then does on GitHub and Notion."""

from dataclasses import dataclass, field, replace
from typing import Any

import httpx
import pytest
from fake_notion import NOW, FakeNotion, Memory, id_of
from fastapi.testclient import TestClient
from helper_world import OTHER, PULL, World

from harness_helper.adaptor.approval_desk import RemoteDesk
from harness_helper.domain.approval_desk import CLOSED_OFFER, ApprovalDesk
from harness_helper.domain.errors import Refused, ServiceError
from harness_helper.domain.models import PullRequest
from harness_helper.domain.task_board import DESK_DOWN, handle
from harness_helper.interactor.approval_server import create_app

ANA = "ana@example.com"


@dataclass
class GitHub(World):
    """Approves like the App does: one commit."""

    approved_commits: list[str] = field(default_factory=list)

    def approve(self, pull: PullRequest, reason: str) -> None:
        self._before("approve")
        self.approved_commits.append(pull.head)

    def is_approved(self, pull: PullRequest) -> bool:
        return pull.head in self.approved_commits


@pytest.fixture
def notion() -> FakeNotion:
    return FakeNotion()


@pytest.fixture
def github() -> GitHub:
    return GitHub(pull=PULL)


def ask(
    notion: FakeNotion, github: GitHub, email: str | None = None, **asked: Any
) -> Any:
    """From the board's request to GitHub, through the real server between them."""
    services: Any = github
    desk = ApprovalDesk(notion.board(), services, services, "ana")
    http = TestClient(create_app(lambda: desk))
    board = notion.board("Pi Roam")
    return handle(
        asked, board, Memory(), NOW, "Pi Roam", lambda _: None, email, RemoteDesk(http)
    )


def offer(notion: FakeNotion, github: GitHub, page: str) -> Any:
    return ask(notion, github, do="read", id=page)["ok"]["approve"]


def approve(
    notion: FakeNotion, github: GitHub, page: str, commit: str = "sha-1", **who: Any
) -> Any:
    return ask(notion, github, do="approve", id=page, commit=commit, **who)


def test_approves_on_github_at_once_and_only_once(
    notion: FakeNotion, github: GitHub
) -> None:
    page = notion.add(1, "In Review", pull=PULL.url)
    shown = offer(notion, github, page)
    assert (shown["isOpen"], shown["commit"]) == (True, "sha-1")
    assert "#9" in shown["hint"]

    first = approve(notion, github, page)["ok"]
    second = approve(notion, github, page)["ok"]

    assert github.approved_commits == ["sha-1"]
    assert first["approve"] == second["approve"]
    assert first["approve"]["isOpen"] is False
    assert first["approve"]["hint"].startswith("Approved.")
    (comment,) = notion.comments[page]
    assert comment["display_name"]["resolved_name"] == "Approvals"
    assert PULL.url in comment["rich_text"][0]["plain_text"]


def test_approves_a_draft_while_the_agent_waits_for_an_answer(
    notion: FakeNotion, github: GitHub
) -> None:
    """The task then goes In Review, or nothing would merge it."""
    github.pull = replace(PULL, is_draft=True)
    page = notion.add(1, "Blocked")
    assert "as it is" in offer(notion, github, page)["hint"]

    task = approve(notion, github, page)["ok"]

    assert github.approved_commits == ["sha-1"]
    assert (task["status"], task["pullRequest"]) == ("In Review", PULL.url)


def test_never_approves_code_that_was_not_on_the_page(
    notion: FakeNotion, github: GitHub
) -> None:
    page = notion.add(1, "In Review", pull=PULL.url)
    github.pull = replace(PULL, head="sha-2")

    answer = approve(notion, github, page, commit="sha-1")

    assert answer["error"] == "changed"
    assert answer["task"]["approve"]["commit"] == "sha-2"
    assert (github.approved_commits, notion.writes) == ([], [])


def test_offers_newer_code_again(notion: FakeNotion, github: GitHub) -> None:
    page = notion.add(1, "In Review", pull=PULL.url)
    approve(notion, github, page)

    github.pull = replace(PULL, head="sha-2")

    assert offer(notion, github, page)["isOpen"] is True


def test_an_approved_one_that_could_not_merge_can_be_tried_again(
    notion: FakeNotion, github: GitHub
) -> None:
    """Such as after a check failed. GitHub has the approval already."""
    github.approved_commits = ["sha-1"]
    page = notion.add(1, "Blocked", pull=PULL.url)
    assert offer(notion, github, page)["isOpen"] is True

    approve(notion, github, page)

    assert notion.status_of(page) == "In Review"
    assert github.approved_commits == ["sha-1"]


@pytest.mark.parametrize(
    ("status", "pull", "columns"),
    [
        ("In Progress", PULL, {}),
        ("Done", PULL, {}),
        ("In Review", PULL, {"is_archived": True}),
        ("In Review", None, {}),
        ("Blocked", replace(PULL, is_open=False), {}),
        ("In Review", replace(PULL, is_for_main=False), {}),
        # The owner may have looked at the one that the task links to
        ("In Review", PULL, {"pull": "https://github.com/me/hexrepo/pull/404"}),
    ],
)
def test_does_not_approve_what_is_not_ready(
    notion: FakeNotion,
    github: GitHub,
    status: str,
    pull: PullRequest | None,
    columns: dict[str, Any],
) -> None:
    github.pull = pull
    page = notion.add(1, status, **columns)

    assert offer(notion, github, page)["isOpen"] is False
    assert "error" in approve(notion, github, page)

    assert (github.approved_commits, notion.writes) == ([], [])


def test_approves_the_one_the_owner_linked(notion: FakeNotion, github: GitHub) -> None:
    github.other = OTHER
    page = notion.add(1, "In Review", pull=OTHER.url)

    approve(notion, github, page, commit=OTHER.head)

    assert github.approved_commits == [OTHER.head]


@pytest.mark.parametrize(
    ("email", "counts"),
    [
        (None, True),  # A board that only the owner can use
        ("ANA@example.com", True),
        ("ben@example.com", False),
        ("guest@example.com", False),
        ("", False),
    ],
)
def test_only_the_owner_can_approve(
    notion: FakeNotion, github: GitHub, email: str | None, counts: bool
) -> None:
    page = notion.add(1, "In Review", pull=PULL.url)

    answer = approve(notion, github, page, email=email)

    assert ("ok" in answer) is counts
    assert bool(github.approved_commits) is counts


def test_does_not_count_if_the_owners_address_may_not_be_read(
    notion: FakeNotion, github: GitHub
) -> None:
    page = notion.add(1, "In Review", pull=PULL.url)
    notion.fail("GET", "/users/ana", 403)

    answer = approve(notion, github, page, email=ANA)

    assert "email" in answer["message"]
    assert github.approved_commits == []


def test_says_when_github_refuses(notion: FakeNotion, github: GitHub) -> None:
    page = notion.add(1, "Blocked", pull=PULL.url)
    github.fail = {"approve": Refused("GitHub answered 422")}

    answer = approve(notion, github, page)

    assert "GitHub refused" in answer["message"]
    assert (notion.status_of(page), notion.writes) == ("Blocked", [])


def test_a_second_try_finishes_what_the_first_one_could_not(
    notion: FakeNotion, github: GitHub
) -> None:
    page = notion.add(1, "Blocked", pull=PULL.url)
    notion.fail("PATCH", page, 502)
    first = approve(notion, github, page)
    assert first["message"] == DESK_DOWN
    notion.failures.clear()

    approve(notion, github, page)

    assert github.approved_commits == ["sha-1"]
    assert notion.status_of(page) == "In Review"


def test_a_comment_that_fails_does_not_undo_an_approval(
    notion: FakeNotion, github: GitHub
) -> None:
    page = notion.add(1, "In Review", pull=PULL.url)
    notion.fail("POST", "/v1/comments", 502)

    assert "ok" in approve(notion, github, page)


def test_a_task_still_opens_when_github_is_down(
    notion: FakeNotion, github: GitHub
) -> None:
    github.fail = {"at": ServiceError("GitHub answered 502")}
    page = notion.add(1, "In Review", pull=PULL.url)

    task = ask(notion, github, do="read", id=page)["ok"]

    assert task["title"] == "Fix it"
    assert task["approve"]["isOpen"] is False
    assert "on GitHub" in task["approve"]["hint"]


def test_says_how_to_approve_where_the_key_is_not_set_up(notion: FakeNotion) -> None:
    services: Any = GitHub(pull=PULL)
    page = notion.add(1, "In Review", pull=PULL.url)

    shown = ApprovalDesk(notion.board(), services, None, "").look(page)

    assert not shown.is_open
    assert "on GitHub" in shown.hint


def test_only_approves_tasks_of_the_view(notion: FakeNotion, github: GitHub) -> None:
    page = notion.add(1, "In Review", pull=PULL.url, is_in_view=False)

    assert approve(notion, github, page)["error"] == "gone"
    assert github.approved_commits == []


@pytest.mark.parametrize("body", [{}, {"id": "../users/me"}, {"id": id_of(1)}, []])
def test_the_server_refuses_bad_requests(body: object) -> None:
    def never() -> ApprovalDesk:
        raise AssertionError

    answer = TestClient(create_app(never)).post("/approvals/approve", json=body)

    assert answer.status_code == 422


@pytest.mark.parametrize("content", ["", "[]", '{"offer": {}}', '{"offer": 1}'])
def test_an_unexpected_answer_is_a_service_error(content: str) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, text=content))
    desk = RemoteDesk(httpx.Client(transport=transport, base_url="http://x"))

    with pytest.raises(ServiceError):
        desk.look("p")


def test_nothing_to_offer_says_nothing() -> None:
    assert (CLOSED_OFFER.is_open, CLOSED_OFFER.hint) == (False, "")
