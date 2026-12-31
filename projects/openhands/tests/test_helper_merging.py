from dataclasses import replace

import pytest
from helper_world import OTHER, PULL, Crash, Service, World

from harness_helper.domain.errors import Refused, ServiceError
from harness_helper.domain.models import Checks, Status


@pytest.fixture
def reviewed(world: World, service: Service) -> Service:
    """p1 is In Review with an approved pull request. Nothing else is To Do."""
    world.add("p1", Status.IN_REVIEW, conversation_id="c")
    world.sessions = {"c": "finished"}
    world.pull = PULL
    world.approved = True
    world.set_status("p2", Status.BACKLOG)
    return service


def test_a_paused_server_merges_nothing(world: World, reviewed: Service) -> None:
    """Another server may be the one in charge, and both would merge it."""
    reviewed.switch(is_on=False)

    reviewed.run()

    assert world.merged == []
    assert world.status_of("p1") == Status.IN_REVIEW


def test_merges_what_the_owner_approved(world: World, reviewed: Service) -> None:
    reviewed.run()

    assert world.merged == ["sha-1"]
    assert world.status_of("p1") == Status.DONE


@pytest.mark.parametrize(
    "change",
    [
        {"approved": False},
        {"check_result": Checks.RUNNING},
        {"pull": None},
    ],
    ids=["not approved", "checks running", "no pull request"],
)
def test_waits_until_it_may_merge(
    world: World, reviewed: Service, change: dict[str, object]
) -> None:
    for name, value in change.items():
        setattr(world, name, value)

    reviewed.run()

    assert world.merged == []
    assert world.status_of("p1") == Status.IN_REVIEW


def test_merges_a_draft_that_the_owner_approved_once_it_is_ready(
    world: World, reviewed: Service
) -> None:
    """Marking it ready can start more checks, so it is merged a pass later."""
    world.pull = replace(PULL, is_draft=True)

    reviewed.run()
    assert (world.merged, world.status_of("p1")) == ([], Status.IN_REVIEW)
    reviewed.run()

    assert (world.merged, world.status_of("p1")) == (["sha-1"], Status.DONE)


def test_says_when_a_draft_can_not_be_marked_as_ready(
    world: World, reviewed: Service
) -> None:
    world.pull = replace(PULL, is_draft=True)
    world.fail = {"mark_ready": Refused("GitHub said no")}

    reviewed.run()

    assert world.status_of("p1") == Status.BLOCKED
    assert "draft" in world.our_comments[-1]


def test_merges_the_pull_request_that_the_owner_linked(
    world: World, reviewed: Service
) -> None:
    world.pull, world.other = None, OTHER
    world.add("p1", Status.IN_REVIEW, conversation_id="c", pull_request=OTHER.url)

    reviewed.run()

    assert world.merged == [OTHER.head]
    assert world.status_of("p1") == Status.DONE


def test_a_linked_pull_request_merged_by_hand_closes_the_task_and_nothing_else(
    world: World, reviewed: Service
) -> None:
    """Its own one was approved too, before the owner linked another."""
    world.other = replace(OTHER, is_open=False, is_merged=True)
    world.add("p1", Status.IN_REVIEW, conversation_id="c", pull_request=OTHER.url)

    reviewed.run()

    assert world.merged == []
    assert world.status_of("p1") == Status.DONE


def test_never_merges_a_task_that_is_not_in_review(
    world: World, reviewed: Service
) -> None:
    world.set_status("p1", Status.BLOCKED)

    reviewed.run()

    assert world.merged == []


def test_says_when_an_approved_pull_request_failed_a_check(
    world: World, reviewed: Service
) -> None:
    world.check_result = Checks.FAILED

    reviewed.run()

    assert world.merged == []
    assert world.status_of("p1") == Status.BLOCKED
    assert "check failed" in world.our_comments[0]


def test_a_refused_merge_says_how_to_go_on(world: World, reviewed: Service) -> None:
    world.fail = {"merge": Refused("GitHub answered 405")}

    reviewed.run()

    assert world.status_of("p1") == Status.BLOCKED
    assert "In Review" in world.our_comments[0]


def test_tries_again_when_github_is_down(world: World, reviewed: Service) -> None:
    world.fail = {"merge": ServiceError("GitHub answered 502")}
    reviewed.run()
    assert world.status_of("p1") == Status.IN_REVIEW
    world.fail = {}

    reviewed.run()

    assert world.status_of("p1") == Status.DONE


def test_never_merges_into_another_branch(world: World, reviewed: Service) -> None:
    world.pull = replace(PULL, is_for_main=False)

    reviewed.run()

    assert world.merged == []
    assert world.status_of("p1") == Status.BLOCKED
    assert "main" in world.our_comments[0]


def test_a_failing_comment_is_not_repeated(world: World, reviewed: Service) -> None:
    world.check_result = Checks.FAILED
    world.fail = {"comment": ServiceError("Notion answered 500")}

    reviewed.run()

    assert world.status_of("p1") == Status.BLOCKED


@pytest.mark.parametrize(
    ("is_merged", "expected"), [(True, Status.DONE), (False, Status.BLOCKED)]
)
def test_notices_a_pull_request_closed_by_hand(
    world: World, reviewed: Service, is_merged: bool, expected: Status
) -> None:
    world.pull = replace(PULL, is_open=False, is_merged=is_merged)

    reviewed.run()

    assert world.merged == []
    assert world.status_of("p1") == expected


@pytest.mark.parametrize("step", ["merge", "update"])
def test_a_crash_after_merging_still_ends_as_done(
    world: World, reviewed: Service, step: str
) -> None:
    target = world.fail_after if step == "merge" else world.fail
    target[step] = Crash()
    with pytest.raises(Crash):
        reviewed.run()
    target.clear()

    reviewed.run()

    assert world.merged == ["sha-1"]
    assert world.status_of("p1") == Status.DONE


def test_a_github_failure_does_not_hold_up_new_tasks(
    world: World, reviewed: Service, caplog: pytest.LogCaptureFixture
) -> None:
    world.set_status("p2", Status.TO_DO)
    world.fail = {"latest": ServiceError("GitHub answered 502")}

    reviewed.run()

    assert "502" in caplog.text
    assert world.status_of("p2") == Status.IN_PROGRESS


def test_a_comment_on_a_merged_task_does_not_wake_the_agent(
    world: World, reviewed: Service
) -> None:
    world.owner_says("Thanks!")

    reviewed.run()

    assert world.status_of("p1") == Status.DONE
    assert world.messages == []
