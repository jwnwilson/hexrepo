"""Tasks that wait for their owner: who is told, and when an agent looks again."""

from dataclasses import replace
from datetime import timedelta

import pytest
from helper_world import LINK, PULL, Crash, Service, World

from harness_helper.domain.errors import ServiceError
from harness_helper.domain.models import Checks, Status
from harness_helper.domain.prompts import REMINDER, WANTS_TO_CLOSE
from harness_helper.domain.waiting import CHECK_AFTER

DAY = timedelta(days=1)


@pytest.fixture
def asked(world: World, service: Service) -> Service:
    """The agent asked a question about p1, which is the only task."""
    del world.tasks_by_id["p2"]
    world.add("p1", owners=("Ana",), link="https://notion.so/p1", task_id="HEX-7")
    service.run()
    service.finish_turn()
    assert world.status_of("p1") == Status.BLOCKED
    return service


def is_checking(world: World) -> bool:
    return "scheduled check" in world.messages[-1]


def test_tells_the_owner_about_a_question(world: World, asked: Service) -> None:
    (notice,) = world.notices

    assert notice.title == "HEX-7 - Task p1 needs your answer"
    assert notice.text == "Which footer?"
    assert notice.owners == ("Ana",)
    assert notice.conversation_id in world.sessions
    assert (notice.task, notice.pull_request) == ("https://notion.so/p1", None)


def test_tells_the_owner_about_a_review_after_each_turn(
    world: World, asked: Service
) -> None:
    world.owner_says("The blue one")
    world.pull = PULL
    world.says = "Done, blue."
    asked.run()
    asked.finish_turn()

    notice = world.notices[-1]
    assert len(world.notices) == 2
    assert notice.title.endswith("is ready for review")
    assert (notice.text, notice.pull_request) == ("Done, blue.", LINK)


def test_tells_the_owner_why_a_turn_failed_without_secrets(
    world: World, service: Service
) -> None:
    service.run()
    world.failed_because = f"token={'x1' * 12}"
    service.finish_turn("error")

    (notice,) = world.notices
    assert "stopped with an error" in notice.text
    assert "x1x1" not in notice.text


def test_tells_the_owner_that_an_approved_task_was_not_merged(
    world: World, service: Service
) -> None:
    service.run()
    world.pull = PULL
    service.finish_turn()
    world.approved, world.check_result = True, Checks.FAILED
    service.run()

    assert world.status_of("p1") == Status.BLOCKED
    assert world.notices[-1].title.endswith("needs your answer")


def test_tells_the_owner_even_if_the_comment_fails(
    world: World, service: Service
) -> None:
    service.run()
    world.pull = PULL
    service.finish_turn()
    world.approved, world.check_result = True, Checks.FAILED
    world.fail["comment"] = ServiceError("Notion is down")
    service.run()

    assert world.notices[-1].title.endswith("needs your answer")


def test_a_message_that_fails_holds_up_nothing(world: World, service: Service) -> None:
    world.fail["notify"] = ServiceError("Pi Roam is down")
    service.run()
    service.finish_turn()
    service.run()

    assert world.status_of("p1") == Status.BLOCKED
    assert world.status_of("p2") == Status.IN_PROGRESS


def test_checks_a_waiting_task_less_and_less_often(
    world: World, asked: Service
) -> None:
    waits = [
        later - earlier
        for earlier, later in zip(
            (timedelta(), *CHECK_AFTER), CHECK_AFTER, strict=False
        )
    ]
    asked.run()  # Notes since when it waits
    for number, wait in enumerate(waits, start=2):
        asked.run(wait - timedelta(hours=1))
        assert len(world.messages) == number - 1
        asked.run(timedelta(hours=1))
        assert is_checking(world)
        assert world.status_of("p1") == Status.BLOCKED
        asked.finish_turn()
        assert world.status_of("p1") == Status.BLOCKED
        assert len(world.notices) == number
        assert world.notices[-1].title.endswith("is still waiting for you")

    asked.run(100 * DAY)
    assert len(world.messages) == 1 + len(CHECK_AFTER)
    assert len(world.sessions) == 1


def test_an_answer_starts_the_wait_again(world: World, asked: Service) -> None:
    asked.run()
    asked.run(CHECK_AFTER[0])
    asked.finish_turn()
    world.owner_says("The blue one")
    asked.run()
    asked.finish_turn()
    sent = len(world.messages)

    asked.run()
    asked.run(CHECK_AFTER[0] - timedelta(hours=1))
    assert len(world.messages) == sent
    asked.run(timedelta(hours=1))
    assert is_checking(world)


def test_one_check_makes_up_for_those_missed_in_a_pause(
    world: World, asked: Service
) -> None:
    asked.run()
    asked.switch(is_on=False)
    asked.run(CHECK_AFTER[-1])
    asked.switch(is_on=True)
    for _ in CHECK_AFTER:
        asked.run()
        asked.finish_turn()

    assert len(world.messages) == 2


def test_no_check_while_the_answer_cannot_be_read(world: World, asked: Service) -> None:
    asked.run()
    world.owner_says("The blue one")
    world.bad_tasks.add("p1 text")
    asked.run(CHECK_AFTER[0])

    assert len(world.messages) == 1


def test_an_answer_goes_before_a_check(world: World, asked: Service) -> None:
    asked.run()
    world.owner_says("The blue one")
    asked.run(CHECK_AFTER[0])

    assert "The blue one" in world.messages[-1]
    assert not is_checking(world)


def test_new_tasks_go_before_a_check(world: World, asked: Service) -> None:
    asked.run()
    world.add("p2")
    asked.run(CHECK_AFTER[0])
    assert world.status_of("p2") == Status.IN_PROGRESS

    asked.finish_turn()
    asked.run()
    assert is_checking(world)


def test_a_check_can_finish_the_task(world: World, asked: Service) -> None:
    asked.run()
    asked.run(CHECK_AFTER[0])
    world.pull = PULL
    asked.finish_turn()

    assert world.status_of("p1") == Status.IN_REVIEW


@pytest.fixture
def checked(world: World, asked: Service) -> Service:
    """A check is looking at p1, which is In Review."""
    world.owner_says("The blue one")
    world.pull = PULL
    asked.run()
    asked.finish_turn()
    asked.run()
    asked.run(CHECK_AFTER[0])
    assert is_checking(world)
    return asked


def test_an_approval_during_a_check_counts(world: World, checked: Service) -> None:
    assert world.status_of("p1") == Status.IN_REVIEW
    world.approved = True
    checked.run()

    assert world.status_of("p1") == Status.DONE
    assert world.merged == [PULL.head]


def test_a_check_that_fails_leaves_the_task_in_review(
    world: World, checked: Service
) -> None:
    checked.finish_turn("error")

    assert world.status_of("p1") == Status.IN_REVIEW
    assert "stopped with an error" in world.our_comments[-1]
    assert world.notices[-1].title.endswith("is still waiting for you")


def test_a_check_never_closes_a_task(world: World, asked: Service) -> None:
    """Nobody asked for it, and closing throws away the pull request."""
    asked.run()
    asked.run(CHECK_AFTER[0])
    world.pull = replace(PULL, is_draft=True)
    world.says = "Nobody answers.\n<!-- task: closed -->"
    asked.finish_turn()
    asked.run()

    assert world.status_of("p1") == Status.BLOCKED
    assert WANTS_TO_CLOSE in world.our_comments[-1]
    assert not world.closed_pulls


def test_a_check_is_sent_once_after_a_crash(world: World, asked: Service) -> None:
    asked.run()
    world.fail_after["send"] = Crash()
    with pytest.raises(Crash):
        asked.run(CHECK_AFTER[0])
    world.fail_after.clear()
    asked.run()
    asked.finish_turn()
    asked.run()

    assert len(world.messages) == 2


def test_no_checks_while_tasks_are_paused(world: World, asked: Service) -> None:
    asked.run()
    asked.switch(is_on=False)
    asked.run(CHECK_AFTER[0])

    assert len(world.messages) == 1


def test_reminds_the_owner_even_without_a_conversation(
    world: World, asked: Service
) -> None:
    asked.run()
    world.sessions.clear()
    asked.run(CHECK_AFTER[0])
    asked.run()

    assert len(world.messages) == 1
    assert len(world.notices) == 2
    assert world.notices[-1].title.endswith("is still waiting for you")
    assert REMINDER in world.our_comments[-1]  # OpenHands has no inbox
    assert world.status_of("p1") == Status.BLOCKED


def test_leaves_the_tasks_of_others_alone(world: World, service: Service) -> None:
    link = "https://roam.example.com/x/hexrepo.agent-tasks/session/c-9"
    world.add("p1", Status.IN_REVIEW, conversation=link, conversation_id="c-9")
    world.add("p2", Status.BLOCKED)  # By somebody who does it without an agent
    service.run()
    service.run(CHECK_AFTER[-1])

    assert not world.messages
    assert not world.notices
