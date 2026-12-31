"""Only the owner, writing in Notion, can approve, and only code they could have seen."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import pytest
from fake_notion import FakeNotion
from station_world import PULL

from approver import watch
from approver.watch import Look, Watcher
from notion_station.calls import Refused, ServiceError
from notion_station.github import PullRequest


class FakePulls:
    def __init__(self) -> None:
        self.pull: PullRequest | None = PULL
        self.approved: list[str] = []
        self.error: Exception | None = None

    def latest(self, branch: str) -> PullRequest | None:
        return self.pull

    def is_approved(self, pull: PullRequest) -> bool:
        return pull.head in self.approved

    def approve(self, pull: PullRequest, body: str) -> None:
        if self.error:
            raise self.error
        self.approved.append(pull.head)


class World:
    def __init__(self) -> None:
        self.notion = FakeNotion()
        self.pulls = FakePulls()
        self.page = self.notion.add(1, "In Review")
        self.looks: Mapping[str, Look] = {}
        self.is_set_up = True

    def look(self) -> None:
        """One pass."""
        pulls: Any = self.pulls if self.is_set_up else None
        watcher = Watcher(self.notion.board(), lambda: pulls, "ana")
        self.looks = watcher.run_pass(self.looks)

    def restart(self) -> None:
        self.looks = {}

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
    assert seen.answers == []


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
        # The page of a task board. An agent may be able to use the owner's login
        ("bot", "Ana (board)"),
        # Pi Roam's connection, whose token its agent can read
        ("roam-bot", "Ana (board)"),
        ("roam-bot", "Ana"),
        ("roam-bot", ""),
    ],
)
def test_nobody_else_can_approve(seen: World, by: str, name: str) -> None:
    seen.notion.say(seen.page, "approve", by=by, name=name)

    seen.look()
    seen.look()

    assert seen.pulls.approved == []


def test_says_where_to_approve_instead_of_on_a_board(seen: World) -> None:
    seen.notion.say(seen.page, "approve", by="bot", name="Ana (board)")

    seen.look()
    seen.look()

    assert seen.answers[1:] == [watch.NOT_HERE]


def test_the_connections_own_words_are_never_an_approval(seen: World) -> None:
    """An agent's last message is posted as one."""
    seen.notion.say(seen.page, "approve", by="bot")

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == ["approve"]


@pytest.mark.parametrize(
    "change", [{"head": "sha-2"}, {"url": "https://github.com/me/hexrepo/pull/10"}]
)
def test_code_pushed_around_the_same_time_needs_another_look(
    seen: World, change: dict[str, str]
) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.pulls.pull = replace(PULL, **change)  # type: ignore[arg-type]

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == [watch.LOOK_AGAIN]

    seen.notion.say(seen.page, "approve", by="ana")
    seen.look()

    assert seen.pulls.approved == [seen.pulls.pull.head]


def test_an_old_approval_does_not_cover_a_later_push(seen: World) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.look()
    seen.pulls.pull = replace(PULL, head="sha-2")

    seen.look()
    seen.look()

    assert seen.pulls.approved == ["sha-1"]


def test_after_a_restart_it_asks_again_because_the_code_may_have_changed(
    seen: World,
) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.restart()

    seen.look()

    assert seen.pulls.approved == []
    assert seen.answers == [watch.LOOK_AGAIN]


def test_after_a_restart_it_leaves_an_approval_it_already_gave(seen: World) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.look()
    seen.restart()

    seen.look()

    assert seen.pulls.approved == ["sha-1"]
    assert seen.answers == []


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
    assert seen.answers == [watch.NOT_READY]


@pytest.mark.parametrize("status", ["To Do", "In Progress", "Blocked", "Done"])
def test_only_reads_tasks_in_review(status: str) -> None:
    """In others, "approve" may answer a question from the agent."""
    world = World()
    world.page = world.notion.add(2, status)
    world.look()
    world.notion.say(world.page, "approve", by="ana")

    world.look()

    assert world.pulls.approved == []
    assert world.answers == []


def test_covers_tasks_in_every_view_because_each_agent_has_its_own() -> None:
    world = World()
    world.page = world.notion.add(2, "In Review", is_in_view=False)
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
    assert seen.answers == []


def test_says_so_once_when_github_refuses(seen: World) -> None:
    seen.notion.say(seen.page, "approve", by="ana")
    seen.pulls.error = Refused("GitHub answered 422")

    seen.look()
    seen.look()

    assert seen.answers == [watch.REFUSED]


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

    assert seen.answers == [watch.NOT_SET_UP]
