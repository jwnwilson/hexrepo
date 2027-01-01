"""The owner drops a task, by telling the agent or by choosing Closed."""

from dataclasses import replace

import pytest
from helper_world import LINK, OTHER, PULL, Service, World

from harness_helper.domain import prompts
from harness_helper.domain.closing import read_last_words
from harness_helper.domain.errors import ServiceError
from harness_helper.domain.models import PullRequest, Status

MARK = "<!-- task: closed -->"
DROPPED = f"I undid the change and stopped the preview.\n\n{MARK}"


@pytest.fixture
def dropped(world: World, service: Service) -> Service:
    """p1 was In Review. The agent is answering the owner, who doesn't want it."""
    world.set_status("p2", Status.BACKLOG)
    service.run()
    world.pull = PULL
    service.finish_turn()
    assert world.status_of("p1") == Status.IN_REVIEW
    world.owner_says("I've changed my mind. Clean up and close this")
    service.run()
    world.says = DROPPED
    return service


def test_closes_the_task_and_its_pull_request(world: World, dropped: Service) -> None:
    dropped.finish_turn()

    assert world.status_of("p1") == Status.CLOSED
    said = world.our_comments[-1]
    assert said.startswith("I undid the change and stopped the preview.")
    assert "without merging" in said
    assert MARK not in said
    assert prompts.HOW_TO_APPROVE not in said

    dropped.run()
    dropped.run()

    assert world.closed_pulls == [PULL.number]
    assert world.merged == []


def test_closes_a_task_that_the_owner_dropped_in_the_tool_itself(
    world: World, dropped: Service
) -> None:
    world.says = "Anything else?"
    dropped.finish_turn()
    world.sessions = dict.fromkeys(world.sessions, "running")
    dropped.run()
    world.says = DROPPED

    dropped.finish_turn()

    assert world.status_of("p1") == Status.CLOSED


def test_an_agent_can_not_drop_a_new_task_by_itself(
    world: World, service: Service
) -> None:
    service.run()
    world.says = f"This is done already.\n\n{MARK}"

    service.finish_turn()

    assert world.status_of("p1") == Status.BLOCKED
    assert MARK not in world.our_comments[-1]
    assert prompts.WANTS_TO_CLOSE in world.our_comments[-1]


@pytest.mark.parametrize(
    ("own", "other", "status", "closed", "words"),
    [
        (None, None, Status.CLOSED, [], "The task is closed."),
        (replace(PULL, is_draft=True), None, Status.CLOSED, [9], "without merging"),
        (None, OTHER, Status.CLOSED, [], "stays open"),
        (
            replace(PULL, is_open=False, is_merged=True),
            None,
            Status.DONE,
            [],
            "already merged",
        ),
        (replace(PULL, is_open=False), None, Status.CLOSED, [], "The task is closed."),
    ],
    ids=["no pull request", "draft", "linked from elsewhere", "merged", "closed"],
)
def test_what_happens_to_the_pull_request(
    world: World,
    dropped: Service,
    own: PullRequest | None,
    other: PullRequest | None,
    status: Status,
    closed: list[int],
    words: str,
) -> None:
    world.pull, world.other = own, other
    link = other.url if other else LINK
    world.tasks_by_id["p1"] = replace(world.tasks_by_id["p1"], pull_request=link)

    dropped.finish_turn()
    dropped.run()

    assert world.status_of("p1") == status
    assert world.closed_pulls == closed
    assert words in world.our_comments[-1]


def test_closes_the_pull_request_when_the_owner_chooses_closed(
    world: World, dropped: Service
) -> None:
    world.says = "Done"
    dropped.finish_turn()
    world.set_status("p1", Status.CLOSED)

    dropped.run()

    assert world.closed_pulls == [PULL.number]


def test_choosing_closed_stops_the_agent(world: World, dropped: Service) -> None:
    world.set_status("p1", Status.CLOSED)

    dropped.run()
    dropped.run()

    assert len(world.stopped) == 1
    assert world.closed_pulls == [PULL.number]


@pytest.mark.parametrize("status", [Status.DONE, Status.BACKLOG])
def test_other_ways_off_the_board_leave_the_pull_request(
    world: World, dropped: Service, status: Status
) -> None:
    world.says = "Done"
    dropped.finish_turn()
    world.set_status("p1", status)

    dropped.run()

    assert world.closed_pulls == []


def test_a_pull_request_that_the_owner_opens_again_stays_open(
    world: World, dropped: Service
) -> None:
    dropped.finish_turn()
    dropped.run()
    world.pull = PULL

    dropped.run()

    assert world.closed_pulls == [PULL.number]


@pytest.mark.parametrize("call", ["latest", "close"])
def test_tries_again_when_github_is_down(
    world: World, dropped: Service, call: str
) -> None:
    world.set_status("p1", Status.CLOSED)
    dropped.run()  # Stops the agent
    world.fail = {call: ServiceError("GitHub answered 502")}

    dropped.run()
    assert world.closed_pulls == []
    world.fail = {}
    dropped.run()

    assert world.closed_pulls == [PULL.number]


def test_says_so_when_notion_has_no_closed_status(
    world: World, dropped: Service
) -> None:
    world.refuses = {Status.CLOSED}

    dropped.finish_turn()

    assert world.status_of("p1") == Status.BLOCKED
    assert prompts.NO_CLOSED_STATUS in world.our_comments[-1]
    assert world.closed_pulls == []


def test_a_closed_task_can_start_again(world: World, dropped: Service) -> None:
    dropped.finish_turn()
    dropped.run()
    world.set_status("p1", Status.TO_DO)

    dropped.run()

    assert world.status_of("p1") == Status.IN_PROGRESS


@pytest.mark.parametrize("line", [MARK, f"  {MARK}  \n\n", f"`{MARK}`"])
def test_reads_the_line_at_the_end(line: str) -> None:
    assert read_last_words(f"Cleaned up.\n\n{line}") == ("Cleaned up.", True)


@pytest.mark.parametrize(
    "message",
    [
        "Cleaned up.",
        "",
        f"End with {MARK}",
        f"{MARK}\n\nThat line closes a task.",
    ],
)
def test_other_words_close_nothing(message: str) -> None:
    assert read_last_words(message) == (message, False)
