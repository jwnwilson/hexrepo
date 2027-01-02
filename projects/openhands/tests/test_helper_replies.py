from dataclasses import replace

import pytest
from helper_world import OTHER, PASS, PULL, Crash, Service, World

from harness_helper.adaptor.files import FileStore
from harness_helper.domain.errors import Busy, Full
from harness_helper.domain.models import Checks, Status
from harness_helper.domain.prompts import GONE, HOW_TO_APPROVE, HOW_TO_MERGE
from harness_helper.domain.rules import MAX_TASKS_PER_DAY, TIME_LIMIT


@pytest.fixture
def asked(world: World, service: Service) -> Service:
    """The agent asked a question about p1. p2 hasn't started."""
    service.run()
    service.finish_turn()
    assert world.status_of("p1") == Status.BLOCKED
    return service


def test_a_reply_continues_the_conversation_before_any_new_task(
    world: World, asked: Service
) -> None:
    world.owner_says("The blue one")

    asked.run()

    assert '<comment from="Ana">\nThe blue one\n' in world.messages[-1]
    assert len(world.sessions) == 1
    assert world.status_of("p1") == Status.IN_PROGRESS
    assert world.status_of("p2") == Status.TO_DO


def test_a_reply_says_which_pull_request_the_owner_linked(
    world: World, asked: Service
) -> None:
    world.other = OTHER
    task = world.tasks_by_id["p1"]
    world.tasks_by_id["p1"] = replace(task, pull_request=OTHER.url)
    world.owner_says("Carry on with this one")

    asked.run()

    assert f"{OTHER.url}, on the branch {OTHER.branch}" in world.messages[-1]


def test_a_reply_can_ask_for_changes_to_the_pull_request(
    world: World, service: Service
) -> None:
    service.run()
    world.pull = PULL
    service.finish_turn()
    world.owner_says("Make it blue")

    service.run()
    assert world.status_of("p1") == Status.IN_PROGRESS

    service.finish_turn()
    assert world.status_of("p1") == Status.IN_REVIEW


def test_a_reply_works_after_the_daily_limit(world: World, service: Service) -> None:
    for number in range(1, MAX_TASKS_PER_DAY + 1):
        world.add(f"p{number}")
        service.run()
        service.finish_turn()
    world.owner_says("Yes")

    service.run()

    assert "Yes" in world.messages[-1]


def test_a_reply_while_the_agent_works_starts_the_next_turn(
    world: World, service: Service
) -> None:
    service.run()
    world.owner_says("Also the header")
    service.run()
    assert len(world.messages) == 1

    service.finish_turn()
    service.run()

    assert "Also the header" in world.messages[-1]


def test_two_replies_go_together_and_only_once(world: World, asked: Service) -> None:
    world.owner_says("Blue")
    world.owner_says("And bold")

    asked.run()
    asked.finish_turn()
    asked.run()

    sent = [text for text in world.messages if "Blue" in text or "And bold" in text]
    assert len(sent) == 1
    assert sent[0].index("Blue") < sent[0].index("And bold")


@pytest.mark.parametrize("moment", ["before", "after"])
@pytest.mark.parametrize("step", ["update", "send"])
def test_a_crash_while_replying_never_loses_or_repeats_it(
    world: World, asked: Service, step: str, moment: str
) -> None:
    world.owner_says("Blue")
    target = world.fail if moment == "before" else world.fail_after
    target[step] = Crash()
    with pytest.raises(Crash):
        asked.run()
    target.clear()

    asked.run()
    asked.run()

    assert len([text for text in world.messages if "Blue" in text]) == 1
    assert world.status_of("p1") == Status.IN_PROGRESS

    world.pull = PULL
    asked.finish_turn()
    assert world.status_of("p1") == Status.IN_REVIEW


def test_a_reply_saved_while_openhands_is_full_runs_later(
    world: World, asked: Service
) -> None:
    world.owner_says("Blue")
    world.is_full = True
    for _ in range(3):
        with pytest.raises(Full):
            asked.run()
    assert len(world.our_comments) == 1

    world.is_full = False
    asked.run()

    assert "running" in world.sessions.values()
    assert len([text for text in world.messages if "Blue" in text]) == 1


def test_to_do_starts_again_while_a_reply_waits_to_be_sent(
    world: World, asked: Service
) -> None:
    world.owner_says("Blue")
    world.is_full = True
    with pytest.raises(Full):
        asked.run()
    world.set_status("p1", Status.TO_DO)
    world.is_full = False

    asked.run()
    asked.run()

    assert len(world.sessions) == 2


@pytest.mark.parametrize("problem", ["full", "deleted"])
def test_says_when_a_reply_could_not_be_sent(
    world: World, asked: Service, problem: str
) -> None:
    world.owner_says("Blue")
    world.is_full = True
    with pytest.raises(Full):
        asked.run()

    if problem == "deleted":
        world.sessions = {}
    asked.run(TIME_LIMIT if problem == "full" else PASS)

    assert world.status_of("p1") == Status.BLOCKED
    assert "send it again" in world.our_comments[-1]


@pytest.mark.parametrize("bad", ["conversation", "comments", "text"])
def test_one_bad_task_does_not_hold_up_the_rest(
    world: World, service: Service, bad: str, caplog: pytest.LogCaptureFixture
) -> None:
    world.add("p0", Status.BLOCKED, conversation_id="bad")
    world.tasks_by_id = dict(sorted(world.tasks_by_id.items()))
    names = {"conversation": "bad", "comments": "p0", "text": "p0 text"}
    world.bad_tasks = {names[bad]}
    world.owner_says("Blue")
    world.comments_on = {"p0"}

    service.run()

    assert "422" in caplog.text
    assert world.status_of("p1") == Status.IN_PROGRESS


def test_a_reply_waits_for_a_busy_conversation(world: World, asked: Service) -> None:
    world.owner_says("Blue")
    world.fail = {"send": Busy("OpenHands answered 409")}
    with pytest.raises(Busy):
        asked.run()
    world.fail = {}
    world.end_turn("running")
    asked.run()
    assert len(world.messages) == 1

    asked.finish_turn()

    assert "Blue" in world.messages[-1]


def test_changed_task_text_goes_with_the_reply(world: World, asked: Service) -> None:
    world.owner_says("Blue")
    asked.run()
    assert "Change the footer." not in world.messages[-1]
    asked.finish_turn()

    world.text = "Change the header."
    world.owner_says("See above")
    asked.run()

    assert "Change the header." in world.messages[-1]


def test_an_edit_alone_does_not_start_the_agent(world: World, asked: Service) -> None:
    world.set_status("p2", Status.DONE)
    world.text = "Change the header."

    asked.run()

    assert len(world.messages) == 1


def test_follows_a_conversation_the_owner_continued_in_openhands(
    world: World, asked: Service
) -> None:
    asked.switch(is_on=False)
    world.end_turn("running")
    asked.run()
    assert world.status_of("p1") == Status.IN_PROGRESS
    assert len(FileStore(asked.folder).load().starts) == 1

    world.pull = PULL
    asked.finish_turn()

    assert world.status_of("p1") == Status.IN_REVIEW


def test_replies_wait_while_paused(world: World, asked: Service) -> None:
    asked.switch(is_on=False)
    world.owner_says("Blue")
    asked.run()
    assert len(world.messages) == 1

    asked.switch(is_on=True)
    asked.run()

    assert "Blue" in world.messages[-1]


def test_a_reply_to_a_task_from_before_replies_existed(
    world: World, service: Service
) -> None:
    world.add("p1", Status.IN_REVIEW, conversation_id="old")
    world.sessions = {"old": "finished"}
    world.pull = PULL
    world.comment("p1", "Here is the pull request")
    world.owner_says("Make it blue")

    service.run()

    assert "Make it blue" in world.messages[-1]


@pytest.mark.parametrize("conversation", ["gone", None])
def test_says_when_there_is_no_conversation_to_continue(
    world: World, service: Service, conversation: str | None
) -> None:
    world.add("p1", Status.IN_REVIEW, conversation_id=conversation)
    world.pull = PULL
    world.owner_says("Make it blue")

    service.run()
    assert world.status_of("p1") == Status.BLOCKED
    assert "To Do" in world.our_comments[-1]

    service.run()
    assert len(world.our_comments) == 1
    assert world.status_of("p2") == Status.IN_PROGRESS


OPENHANDS = "https://agents.example.com/conversations/c"
PI_ROAM = "https://roam.example.com/x/hexrepo.agent-tasks/session/c"


@pytest.mark.parametrize(
    ("name", "link"), [("OpenHands", PI_ROAM), ("Pi Roam", OPENHANDS)]
)
def test_says_once_which_tool_has_the_conversation(
    world: World, service: Service, name: str, link: str
) -> None:
    """The owner gave the task to another tool, or a view shows it by mistake. Then
    the tool that has the conversation answers, so the status is left alone."""
    service.tool = replace(service.tool, name=name)
    world.add("p1", Status.IN_REVIEW, conversation_id="c", conversation=link)
    world.pull = PULL
    world.owner_says("Make it blue")

    service.run()
    service.run()

    assert world.status_of("p1") == Status.IN_REVIEW
    (comment,) = world.our_comments
    assert "To Do" in comment
    assert world.status_of("p2") == Status.IN_PROGRESS


def test_still_answers_for_a_server_that_has_moved(
    world: World, service: Service
) -> None:
    old = "https://old.example.com/conversations/c"
    world.add("p1", Status.IN_REVIEW, conversation_id="c", conversation=old)
    world.owner_says("Make it blue")

    service.run()

    assert GONE in world.our_comments[-1]


@pytest.fixture
def delivered(world: World, service: Service) -> Service:
    """p1 is In Review, with a pull request that nobody has approved yet."""
    service.run()
    world.pull = PULL
    service.finish_turn()
    world.set_status("p2", Status.BACKLOG)
    assert world.status_of("p1") == Status.IN_REVIEW
    return service


def test_the_agent_never_gets_an_approval(world: World, delivered: Service) -> None:
    """The approver acts on it. A new turn could change what was approved."""
    world.owner_says("Approve")

    delivered.run()

    assert world.status_of("p1") == Status.IN_REVIEW
    assert len(world.messages) == 1


def test_feedback_beside_an_approval_still_reaches_the_agent(
    world: World, delivered: Service
) -> None:
    world.owner_says("approve")
    world.owner_says("Wait, make it blue first")

    delivered.run()

    assert "make it blue" in world.messages[-1]
    assert ">\napprove\n<" not in world.messages[-1]


def test_an_approval_that_failed_a_check_does_not_wake_the_agent(
    world: World, delivered: Service
) -> None:
    world.owner_says("approve")
    world.approved = True
    world.check_result = Checks.FAILED

    delivered.run()
    delivered.run()

    assert world.status_of("p1") == Status.BLOCKED
    assert len(world.messages) == 1


def test_the_same_word_can_answer_a_question(world: World, asked: Service) -> None:
    world.owner_says("approve")

    asked.run()

    assert ">\napprove\n<" in world.messages[-1]


def test_says_how_to_approve_when_the_work_is_ready(
    world: World, delivered: Service
) -> None:
    assert world.our_comments[-1].endswith(HOW_TO_APPROVE)


def test_says_to_merge_on_github_where_nothing_approves(
    world: World, service: Service
) -> None:
    service.tool = replace(service.tool, merges_approved=False)
    service.run()
    world.pull = PULL

    service.finish_turn()

    assert world.our_comments[-1].endswith(HOW_TO_MERGE)
