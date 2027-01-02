"""Pull requests without a task: approved on the board or by `approve-pr`, then merged."""

from dataclasses import replace
from typing import Any

import pytest
from fake_notion import NOW, FakeNotion, Memory
from fastapi.testclient import TestClient
from helper_world import OTHER, PULL
from test_helper_desk import ANA, GitHub

from harness_helper.adaptor.approval_desk import RemoteDesk
from harness_helper.domain.approval_desk import ApprovalDesk
from harness_helper.domain.errors import Refused, ServiceError
from harness_helper.domain.models import Checks, PullRequest
from harness_helper.domain.pull_desk import REVIEW
from harness_helper.domain.pull_merging import PullMerger
from harness_helper.domain.rules import branch_name
from harness_helper.domain.task_board import handle
from harness_helper.interactor.approval_server import create_app
from harness_helper.interactor.approve_pr import approve_pr

CHAT = replace(OTHER, head="a" * 40, title="Draw with WebGL")


@pytest.fixture
def notion() -> FakeNotion:
    return FakeNotion()


@pytest.fixture
def github() -> GitHub:
    return GitHub(other=CHAT)


def remote(notion: FakeNotion, github: GitHub, has_approver: bool = True) -> RemoteDesk:
    services: Any = github
    approver = services if has_approver else None
    desk = ApprovalDesk(notion.board(), services, approver, "ana")
    return RemoteDesk(TestClient(create_app(lambda: desk)))


def ask(
    notion: FakeNotion, github: GitHub, email: str | None = None, **asked: Any
) -> Any:
    board, desk = notion.board("Pi Roam"), remote(notion, github)
    return handle(asked, board, Memory(), NOW, "Pi Roam", lambda _: None, email, desk)


def merge(github: GitHub) -> None:
    services: Any = github
    PullMerger(services).run_pass()


def test_the_button_approves_once_and_then_it_is_merged(
    notion: FakeNotion, github: GitHub
) -> None:
    (shown,) = ask(notion, github, do="pulls")["ok"]["pulls"]
    assert (shown["number"], shown["title"]) == (85, "Draw with WebGL")
    assert shown["approve"]["isOpen"] is True
    merge(github)
    assert github.merged == []

    request: Any = {
        "do": "approve-pull",
        "number": 85,
        "commit": shown["approve"]["commit"],
    }
    first = ask(notion, github, **request)["ok"]["pull"]
    assert ask(notion, github, **request)["ok"]["pull"] == first

    assert first["approve"]["isOpen"] is False
    assert github.approved_commits == [CHAT.head]
    merge(github)
    assert github.merged == [CHAT.head]


def test_the_command_shows_a_pull_request_and_approves_the_commit_named(
    notion: FakeNotion, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    desk = remote(notion, github)

    assert approve_pr(desk, ["#85"]) == 0
    assert f"approve-pr 85 {CHAT.head}" in capsys.readouterr().out
    assert approve_pr(desk, ["85", "b" * 40]) == 1
    assert "code changed" in capsys.readouterr().err
    assert github.approved_commits == []

    assert approve_pr(desk, ["85", CHAT.head[:7]]) == 0
    assert "Approved at commit" in capsys.readouterr().out
    assert github.approved_commits == [CHAT.head]


@pytest.mark.parametrize(
    "args", [[], ["85", "--force"], ["0"], ["85", "abcdef1", "abcdef1"], ["main"]]
)
def test_the_command_explains_itself(
    notion: FakeNotion, github: GitHub, args: list[str]
) -> None:
    assert approve_pr(remote(notion, github), args) == 2
    assert github.approved_commits == []


@pytest.mark.parametrize(
    "pull",
    [
        None,
        replace(CHAT, is_for_main=False),
        replace(CHAT, is_open=False),
        replace(CHAT, head="b" * 40),
    ],
    ids=["none", "another branch", "closed", "newer code"],
)
def test_approves_nothing_else(
    notion: FakeNotion, github: GitHub, pull: PullRequest | None
) -> None:
    github.other = pull

    answer = ask(notion, github, do="approve-pull", number=85, commit=CHAT.head)

    assert answer["error"] == "invalid"
    assert github.approved_commits == []


def test_says_when_the_code_changed_while_it_was_approved(
    notion: FakeNotion, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GitHub then ignores the approval, and so must the merge."""

    def push(pull: PullRequest, reason: str) -> None:
        github.reviews[pull.head] = [reason]
        github.other = replace(CHAT, head="b" * 40)

    monkeypatch.setattr(github, "approve", push)

    answer = ask(notion, github, do="approve-pull", number=85, commit=CHAT.head)

    assert "changed" in answer["message"]
    merge(github)
    assert github.merged == []


@pytest.mark.parametrize(
    ("email", "approved"), [(ANA, True), ("sam@example.com", False), ("", False)]
)
def test_on_openhands_board_only_the_owner_can(
    notion: FakeNotion, github: GitHub, email: str, approved: bool
) -> None:
    ask(notion, github, email, do="approve-pull", number=85, commit=CHAT.head)

    assert bool(github.approved_commits) is approved


def test_says_when_approving_is_not_set_up(
    notion: FakeNotion, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    desk = remote(notion, github, has_approver=False)
    github.fail = {"at": ServiceError("It has no token to ask with")}

    assert approve_pr(desk, ["85", CHAT.head]) == 1
    assert "set up" in capsys.readouterr().err


def test_an_outage_is_not_taken_for_an_answer(
    notion: FakeNotion, github: GitHub
) -> None:
    github.fail = {"at": ServiceError("down"), "open": ServiceError("down")}

    listed = ask(notion, github, do="pulls")
    answer = ask(notion, github, do="approve-pull", number=85, commit=CHAT.head)

    assert "ok" not in listed
    assert "may still have worked" in answer["message"]


@pytest.mark.parametrize("is_linked", [False, True], ids=["own branch", "linked"])
def test_a_tasks_pull_request_is_approved_through_its_task(
    notion: FakeNotion, github: GitHub, is_linked: bool
) -> None:
    """Or it would be merged before its agent starts, and the task never be Done."""
    page = notion.add(1, "To Do", pull=CHAT.url if is_linked else None)
    pull = CHAT if is_linked else replace(PULL, branch=branch_name(page))
    github.other, github.pull = (pull, None) if is_linked else (None, pull)
    request: Any = {"do": "approve-pull", "number": pull.number, "commit": pull.head}
    assert ask(notion, github, do="pulls")["ok"]["pulls"] == []
    assert "doesn't wait" in ask(notion, github, **request)["message"]

    notion.pages[page]["properties"]["Status"]["status"]["name"] = "Blocked"
    assert ask(notion, github, **request)["ok"]["pull"]["approve"]["isOpen"] is False

    assert notion.status_of(page) == "In Review"
    assert github.approved_commits == [pull.head]
    merge(github)
    assert github.merged == []  # The task's own rules do that


def test_a_tasks_own_agent_can_be_asked_to_approve(
    notion: FakeNotion, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    """Asking makes it work, so its task is In Progress by then."""
    page = notion.add(1, "In Progress")
    draft = replace(PULL, branch=branch_name(page), head="c" * 40, is_draft=True)
    github.other, github.pull = None, draft
    desk = remote(notion, github)
    assert approve_pr(desk, ["9", draft.head]) == 1
    assert "draft" in capsys.readouterr().err

    github.pull = replace(draft, is_draft=False)
    assert approve_pr(desk, ["9", draft.head]) == 0
    assert approve_pr(desk, ["9", draft.head]) == 0

    assert github.approved_commits == [draft.head]
    assert notion.status_of(page) == "In Progress"
    merge(github)
    assert github.merged == []  # Only once its turn has ended


def test_a_finished_task_does_not_hold_back_what_it_links_to(
    notion: FakeNotion, github: GitHub
) -> None:
    notion.add(1, "Done", pull=CHAT.url)

    assert len(ask(notion, github, do="pulls")["ok"]["pulls"]) == 1


@pytest.mark.parametrize("result", [Checks.RUNNING, Checks.FAILED])
def test_waits_for_the_checks(github: GitHub, result: Checks) -> None:
    github.reviews = {CHAT.head: [REVIEW]}
    github.check_result = result
    merge(github)
    assert github.merged == []

    github.check_result = Checks.PASSED
    merge(github)
    assert github.merged == [CHAT.head]


def test_an_approval_given_elsewhere_merges_nothing(
    notion: FakeNotion, github: GitHub
) -> None:
    """The owner may not expect that on GitHub, but can still approve it here."""
    github.reviews = {CHAT.head: ["Looks good"]}
    merge(github)
    assert github.merged == []

    ask(notion, github, do="approve-pull", number=85, commit=CHAT.head)
    merge(github)

    assert github.merged == [CHAT.head]


def test_marks_a_draft_as_ready_first(github: GitHub) -> None:
    github.other, github.pull = None, replace(CHAT, is_draft=True)
    github.reviews = {CHAT.head: [REVIEW]}

    merge(github)
    assert github.merged == []
    merge(github)

    assert github.merged == [CHAT.head]


def test_one_that_can_not_be_merged_does_not_hold_up_the_next(
    github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.pull = PULL
    github.reviews = {PULL.head: [REVIEW], CHAT.head: [REVIEW]}
    real = github.merge

    def refuse_first(pull: PullRequest) -> None:
        if pull == PULL:
            raise Refused("It has conflicts")
        real(pull)

    monkeypatch.setattr(github, "merge", refuse_first)

    merge(github)

    assert github.merged == [CHAT.head]
