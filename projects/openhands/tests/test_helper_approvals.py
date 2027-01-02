"""Only the owner can approve, and only code they could have seen."""

from collections.abc import Mapping
from dataclasses import replace

import pytest
from fake_notion import FakeNotion
from helper_world import LINK, OTHER, PULL

from harness_helper.domain import approvals
from harness_helper.domain.approvals import Approvals
from harness_helper.domain.errors import Refused, ServiceError
from harness_helper.domain.models import Checks, Look, PullRequest


class FakeGitHub:
    """Both the pull requests and the approver."""

    def __init__(self) -> None:
        self.pull: PullRequest | None = PULL
        self.other: PullRequest | None = None
        self.approved: list[str] = []
        self.error: Exception | None = None

    def latest(self, branch: str) -> PullRequest | None:
        return self.pull

    def at(self, number: int) -> PullRequest | None:
        found = (pull for pull in (self.pull, self.other) if pull)
        return next((pull for pull in found if pull.number == number), None)

    def repository(self) -> str:
        return "me/hexrepo"

    def open(self) -> tuple[PullRequest, ...]:
        raise AssertionError("Only the job for those without a task lists them")

    def approvals(self, pull: PullRequest) -> tuple[str, ...]:
        raise AssertionError("Only the job for those without a task reads it")

    def checks(self, pull: PullRequest) -> Checks:
        raise AssertionError("Only the tasks' job looks at the checks")

    def mark_ready(self, pull: PullRequest) -> None:
        raise AssertionError("Only the tasks' job does this")

    def merge(self, pull: PullRequest) -> None:
        raise AssertionError("Only the tasks' job merges")

    def close(self, pull: PullRequest) -> None:
        raise AssertionError("Only the tasks' job closes them")

    def is_approved(self, pull: PullRequest) -> bool:
        return pull.head in self.approved

    def approve(self, pull: PullRequest, reason: str) -> None:
        if self.error:
            raise self.error
        self.approved.append(pull.head)


class MemoryLooks:
    def __init__(self) -> None:
        self.looks: Mapping[str, Look] = {}

    def load(self) -> Mapping[str, Look]:
        return self.looks

    def save(self, looks: Mapping[str, Look]) -> None:
        self.looks = looks


class World:
    def __init__(self) -> None:
        self.notion = FakeNotion()
        self.pulls = FakeGitHub()
        self.page = self.notion.add(1, "In Review", pull=LINK)
        self.store = MemoryLooks()
        self.is_set_up = True

    def look(self) -> None:
        """One pass."""
        approver = self.pulls if self.is_set_up else None
        Approvals(
            self.notion.board(), self.pulls, approver, "ana", self.store
        ).run_pass()

    def link(self, link: str | None) -> None:
        self.notion.pages[self.page]["properties"]["Pull request"]["url"] = link

    def forget(self) -> None:
        self.store = MemoryLooks()

    @property
    def answers(self) -> list[str]:
        return [
            c["rich_text"][0]["plain_text"]
            for c in self.notion.comments[self.page]
            if c["created_by"]["id"] == "bot"
        ]


@pytest.fixture
def seen() -> World:
    """The task has been In Review for a while."""
    world = World()
    world.look()
    return world


@pytest.mark.parametrize("words", ["approve", "Approved.", " APPROVE! "])
def test_approves_what_the_owner_approved(seen: World, words: str) -> None:
    seen.notion.say(seen.page, words, by="ana")

    seen.look()
    seen.look()

    assert seen.pulls.approved == ["sha-1"]
    assert seen.answers == [approvals.approved(PULL)]
    assert LINK in seen.answers[0]


@pytest.mark.parametrize(
    "words", ["approve it once the tests pass", "don't approve", "looks good", ""]
)
def test_anything_more_than_the_word_is_for_the_agent(seen: World, words: str) -> None:
    seen.notion.say(seen.page, words, by="ana")

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == []


@pytest.mark.parametrize(
    ("by", "name"),
    [
        ("ben", ""),
        # Others may use OpenHands' task board too
        ("bot", "Ben (board)"),
        ("bot", "Someone (board)"),
        ("roam-bot", "Ana"),
        ("roam-bot", ""),
    ],
)
def test_nobody_else_can_approve(seen: World, by: str, name: str) -> None:
    seen.notion.say(seen.page, "approve", by=by, name=name)

    seen.look()
    seen.look()

    assert seen.pulls.approved == []


@pytest.mark.parametrize(
    ("by", "name"),
    [
        ("bot", "Ana (board)"),  # OpenHands' board knows who is logged in
        ("roam-bot", "Owner (board)"),  # Nobody else can use Pi Roam's
    ],
)
def test_the_owner_can_approve_on_a_board(seen: World, by: str, name: str) -> None:
    seen.notion.say(seen.page, "approve", by=by, name=name)

    seen.look()
    seen.look()

    assert seen.pulls.approved == ["sha-1"]
    assert seen.answers[-1] == approvals.approved(PULL)


def test_an_approval_on_a_board_waits_for_the_owners_name(seen: World) -> None:
    """Without the name, nobody can tell whose approval it is."""
    seen.notion.fail("GET", "/v1/users/ana", 502)
    seen.notion.say(seen.page, "approve", by="roam-bot", name="Ana (board)")
    seen.look()
    assert (seen.pulls.approved, seen.answers) == ([], [])
    seen.notion.failures.clear()

    seen.look()

    assert seen.pulls.approved == ["sha-1"]


def test_answers_an_approval_that_github_already_has(seen: World) -> None:
    """Or the board would wait for the answer."""
    seen.pulls.approved = ["sha-1"]
    seen.notion.say(seen.page, "approve", by="ana")

    seen.look()

    assert seen.pulls.approved == ["sha-1"]
    assert seen.answers == [approvals.approved(PULL)]


def test_says_who_can_approve(seen: World) -> None:
    seen.notion.say(seen.page, "approve", by="ben")

    seen.look()
    seen.look()

    assert seen.answers == [approvals.NOT_THE_OWNER]


def test_the_connections_own_words_are_never_an_approval(seen: World) -> None:
    """An agent's last message is posted as one."""
    seen.notion.say(seen.page, "approve", by="bot")

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == ["approve"]


@pytest.mark.parametrize("passes", [0, 3])
def test_code_pushed_since_the_review_began_needs_another_look(
    seen: World, passes: int
) -> None:
    """The owner may have had the old code open all that time."""
    seen.pulls.pull = replace(PULL, head="sha-2")
    for _ in range(passes):
        seen.look()
    seen.notion.say(seen.page, "approve", by="ana")

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == [approvals.LOOK_AGAIN]

    seen.notion.say(seen.page, "approve", by="ana")
    seen.look()

    assert seen.pulls.approved == ["sha-2"]


def test_a_change_that_was_undone_needs_another_look_too(seen: World) -> None:
    for link in ("https://github.com/me/hexrepo/pull/1", LINK):
        seen.link(link)
        seen.look()
    seen.notion.say(seen.page, "approve", by="ana")

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == [approvals.LOOK_AGAIN]


@pytest.mark.parametrize("link", ["https://github.com/me/hexrepo/pull/1", None])
def test_only_approves_the_pull_request_that_the_task_links_to(
    seen: World, link: str | None
) -> None:
    """An agent can change the link, and show the owner a harmless one."""
    seen.link(link)
    seen.notion.say(seen.page, "approve", by="ana")

    seen.look()
    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == [approvals.WRONG_LINK]


@pytest.mark.parametrize("own", [None, PULL], ids=["no other", "one of its own"])
def test_approves_the_pull_request_that_the_owner_linked(
    own: PullRequest | None,
) -> None:
    """The task was to finish one that already existed, on another branch."""
    world = World()
    world.pulls.pull, world.pulls.other = own, OTHER
    world.link(f"{OTHER.url}/files")
    world.look()
    world.notion.say(world.page, "approve", by="ana")

    world.look()

    assert world.pulls.approved == [OTHER.head]
    assert world.answers == [approvals.approved(OTHER)]


def test_another_link_needs_another_look(seen: World) -> None:
    """An agent may be able to change it on a task board, so nobody can approve a
    pull request they weren't shown."""
    seen.pulls.other = OTHER
    seen.link(OTHER.url)
    seen.notion.say(seen.page, "approve", by="ana")

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == [approvals.LOOK_AGAIN]

    seen.notion.say(seen.page, "approve", by="ana")
    seen.look()

    assert seen.pulls.approved == [OTHER.head]


def move(world: World, status: str) -> None:
    columns = world.notion.pages[world.page]["properties"]
    columns["Status"]["status"] = {"name": status}
    world.look()


@pytest.mark.parametrize("is_noticed_first", [True, False])
def test_leaving_review_and_coming_back_does_not_hide_another_link(
    seen: World, is_noticed_first: bool
) -> None:
    """The task boards can move a task too."""
    seen.pulls.other = OTHER
    seen.link(OTHER.url)
    if is_noticed_first:
        seen.look()
    move(seen, "Backlog")
    move(seen, "In Review")
    seen.notion.say(seen.page, "approve", by="ana")

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == [approvals.LOOK_AGAIN]


def test_one_approval_is_enough_after_the_agent_changed_the_code(seen: World) -> None:
    seen.pulls.pull = replace(PULL, head="sha-2")
    seen.look()
    move(seen, "In Progress")
    move(seen, "In Review")
    seen.notion.say(seen.page, "approve", by="ana")

    seen.look()

    assert seen.pulls.approved == ["sha-2"]


def test_an_old_approval_does_not_cover_a_later_push(seen: World) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.look()
    seen.pulls.pull = replace(PULL, head="sha-2")

    seen.look()
    seen.look()

    assert seen.pulls.approved == ["sha-1"]


def test_without_a_record_it_asks_again_because_the_code_may_have_changed(
    seen: World,
) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.forget()

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == [approvals.LOOK_AGAIN]


def test_without_a_record_it_leaves_an_approval_it_already_gave(seen: World) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.look()
    seen.forget()

    seen.look()

    assert seen.pulls.approved == ["sha-1"]
    assert seen.answers == [approvals.approved(PULL)]


def test_a_later_comment_takes_the_approval_back(seen: World) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.notion.say(seen.page, "wait, change the title first", by="ana")

    seen.look()

    assert seen.pulls.approved == []


@pytest.mark.parametrize(
    "pull",
    [
        None,
        replace(PULL, is_draft=True),
        replace(PULL, is_open=False),
        replace(PULL, is_for_main=False),
    ],
    ids=["none", "draft", "closed", "another branch"],
)
def test_only_approves_a_pull_request_that_is_ready(
    seen: World, pull: PullRequest | None
) -> None:
    seen.pulls.pull = pull
    seen.look()
    seen.notion.say(seen.page, "approve", by="ana")

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == [approvals.NOT_READY]


@pytest.mark.parametrize("status", ["To Do", "In Progress", "Blocked", "Done"])
def test_only_reads_tasks_in_review(status: str) -> None:
    """In others, "approve" may answer a question from the agent."""
    world = World()
    world.page = world.notion.add(2, status, pull=LINK)
    world.look()
    world.notion.say(world.page, "approve", by="ana")

    world.look()

    assert world.pulls.approved == []
    assert world.answers == []


def test_covers_tasks_in_every_view_because_each_agent_has_its_own() -> None:
    world = World()
    world.page = world.notion.add(2, "In Review", pull=LINK, is_in_view=False)
    world.look()
    world.notion.say(world.page, "approve", by="ana")

    world.look()

    assert world.pulls.approved == ["sha-1"]


def test_tries_again_when_github_is_down(seen: World) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.pulls.error = ServiceError("GitHub answered 502")
    seen.look()
    seen.pulls.error = None

    seen.look()

    assert seen.pulls.approved == ["sha-1"]
    assert seen.answers == [approvals.approved(PULL)]


def test_says_so_once_when_github_refuses(seen: World) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.pulls.error = Refused("GitHub answered 422")

    seen.look()
    seen.look()

    assert seen.answers == [approvals.REFUSED]


def test_one_broken_task_does_not_hold_up_the_others(seen: World) -> None:
    broken = seen.notion.add(0, "In Review")
    del seen.notion.comments[broken]
    seen.notion.say(seen.page, "approve", by="ana")
    # Notion doesn't find the comments of the first one
    seen.look()

    assert seen.pulls.approved == ["sha-1"]


def test_says_so_when_it_is_not_set_up(seen: World) -> None:
    seen.is_set_up = False
    seen.notion.say(seen.page, "approve", by="ana")

    seen.look()
    seen.look()

    assert seen.answers == [approvals.NOT_SET_UP]
