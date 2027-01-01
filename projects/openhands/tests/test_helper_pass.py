from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from helper_world import LINK, NOW, OTHER, PULL, Crash, Service, World

from harness_helper.domain.errors import PageGone, ServiceError
from harness_helper.domain.models import Status, Tool
from harness_helper.domain.prompts import MAX_QUOTE
from harness_helper.domain.rules import MAX_TASKS_PER_DAY, TIME_LIMIT


def test_starts_the_oldest_task(world: World, service: Service) -> None:
    service.run()

    assert world.status_of("p1") == Status.IN_PROGRESS
    assert world.status_of("p2") == Status.TO_DO
    assert "Change the footer." in world.messages[0]


def test_leaves_a_task_that_is_still_being_written(
    world: World, service: Service
) -> None:
    world.add("p1", edited_at=NOW)

    service.run()

    assert world.status_of("p1") == Status.TO_DO
    assert world.status_of("p2") == Status.IN_PROGRESS


def test_gives_the_agent_comments_from_before_it_started(
    world: World, service: Service
) -> None:
    world.owner_says("Keep the links")
    service.run()
    assert '<comment from="Ana">\nKeep the links\n' in world.messages[0]

    service.finish_turn()
    service.run()

    assert not [text for text in world.messages[1:] if "Keep the links" in text]


def test_works_on_one_task_at_a_time(world: World, service: Service) -> None:
    service.run()
    service.run()

    assert len(world.sessions) == 1


def test_hands_over_the_pull_request_then_takes_the_next_task(
    world: World, service: Service
) -> None:
    service.run()
    world.pull = PULL

    service.finish_turn()
    assert world.status_of("p1") == Status.IN_REVIEW
    assert world.links["p1"] == LINK
    assert "Which footer?" in world.our_comments[0]

    service.run()
    assert world.status_of("p2") == Status.IN_PROGRESS


def test_continues_the_pull_request_that_the_owner_linked(
    world: World, service: Service
) -> None:
    world.add("p1", pull_request=OTHER.url)
    world.other = OTHER

    service.run()
    service.finish_turn()

    assert f"Work on the branch {OTHER.branch}." in world.messages[0]
    assert world.status_of("p1") == Status.IN_REVIEW
    assert world.links["p1"] == OTHER.url


@pytest.mark.parametrize(
    "change",
    [{"is_open": False, "is_merged": True}, {"is_for_main": False, "branch": "main"}],
    ids=["merged", "into another branch"],
)
def test_never_works_on_a_linked_pull_request_that_cannot_be_used(
    world: World, service: Service, change: dict[str, Any]
) -> None:
    """The link is still there when a finished task is started again."""
    world.add("p1", pull_request=OTHER.url)
    world.other = replace(OTHER, **change)

    service.run()

    assert "Work on the branch agent/notion-p1." in world.messages[0]

    world.pull = PULL
    service.finish_turn()

    assert world.links["p1"] == PULL.url


@pytest.mark.parametrize(
    "pull",
    [None, replace(PULL, is_draft=True), replace(PULL, is_open=False)],
)
def test_asks_for_an_answer_without_a_finished_pull_request(
    world: World, service: Service, pull: None
) -> None:
    service.run()
    world.pull = pull

    service.finish_turn()

    assert world.status_of("p1") == Status.BLOCKED
    assert "Which footer?" in world.our_comments[0]
    assert "Reply here" in world.our_comments[0]


def test_links_a_draft_as_soon_as_the_agent_opened_it(
    world: World, service: Service
) -> None:
    """So the owner finds it even if the agent stops with a question or an error."""
    service.run()
    world.pull = replace(PULL, is_draft=True)

    service.run()

    assert world.status_of("p1") == Status.IN_PROGRESS
    assert world.links["p1"] == PULL.url


def test_a_link_that_can_not_be_saved_does_not_hold_up_the_task(
    world: World, service: Service
) -> None:
    service.run()
    world.pull = replace(PULL, is_draft=True)
    world.fail = {"edit": ServiceError("Notion answered 502")}

    service.finish_turn()

    assert world.status_of("p1") == Status.BLOCKED


def test_a_long_message_links_to_the_rest(world: World, service: Service) -> None:
    world.says = "x" * 2 * MAX_QUOTE
    service.run()

    service.finish_turn()

    assert len(world.our_comments[0]) < 2 * MAX_QUOTE
    assert "https://agents.example.com/conversations/" in world.our_comments[0]


def test_stops_a_turn_that_runs_too_long(world: World, service: Service) -> None:
    service.run()
    service.run(TIME_LIMIT)

    assert len(world.stopped) == 1
    assert world.status_of("p1") == Status.BLOCKED


def test_keeps_trying_to_stop_before_saying_it_has(
    world: World, service: Service
) -> None:
    service.run()
    world.fail = {"stop": ServiceError("OpenHands answered 500")}
    with pytest.raises(ServiceError):
        service.run(TIME_LIMIT)
    assert world.status_of("p1") == Status.IN_PROGRESS

    world.fail = {}
    service.run()
    assert world.status_of("p1") == Status.BLOCKED


@pytest.mark.parametrize("status", [Status.BACKLOG, Status.DONE])
def test_stops_when_the_owner_drops_the_task(
    world: World, service: Service, status: Status
) -> None:
    service.run()
    world.set_status("p1", status)

    service.run()
    assert len(world.stopped) == 1
    assert world.status_of("p1") == status

    service.run()
    assert world.status_of("p2") == Status.IN_PROGRESS


@pytest.mark.parametrize("text", ["", None], ids=["empty", "unreadable"])
def test_blocks_a_task_it_cannot_read(
    world: World, service: Service, text: str | None
) -> None:
    world.text = text

    service.run()

    assert world.status_of("p1") == Status.BLOCKED
    assert world.our_comments
    assert not world.sessions


def test_to_do_starts_a_task_again_from_nothing(world: World, service: Service) -> None:
    service.run()
    service.finish_turn("error")
    world.set_status("p1", Status.TO_DO)

    service.run()

    assert len(world.sessions) == 2
    assert world.status_of("p1") == Status.IN_PROGRESS


def test_to_do_also_starts_a_running_task_again(world: World, service: Service) -> None:
    service.run()
    world.set_status("p1", Status.TO_DO)

    service.run()
    assert len(world.stopped) == 1

    service.run()
    assert len(world.sessions) == 2
    assert world.status_of("p1") == Status.IN_PROGRESS


def test_stops_starting_tasks_at_the_daily_limit(
    world: World, service: Service
) -> None:
    for number in range(MAX_TASKS_PER_DAY + 1):
        world.add(f"p{number}")
    world.pull = PULL
    for _ in range(MAX_TASKS_PER_DAY + 1):
        service.run()
        service.finish_turn()
    assert len(world.sessions) == MAX_TASKS_PER_DAY

    service.run(timedelta(days=1))
    assert len(world.sessions) == MAX_TASKS_PER_DAY + 1


def test_pausing_finishes_the_current_task_but_starts_no_more(
    world: World, service: Service
) -> None:
    service.run()
    service.switch(is_on=False)
    world.pull = PULL

    service.finish_turn()
    service.run()

    assert world.status_of("p1") == Status.IN_REVIEW
    assert world.status_of("p2") == Status.TO_DO


@pytest.mark.parametrize("moment", ["before", "after"])
@pytest.mark.parametrize("step", ["update", "start"])
def test_a_crash_while_starting_never_makes_two_sessions(
    world: World, service: Service, step: str, moment: str
) -> None:
    target = world.fail if moment == "before" else world.fail_after
    target[step] = Crash()
    with pytest.raises(Crash):
        service.run()
    target.clear()

    service.run()
    service.run()

    assert len(world.sessions) == len(world.messages) == 1
    assert world.status_of("p1") == Status.IN_PROGRESS
    assert world.status_of("p2") == Status.TO_DO


@pytest.mark.parametrize("failure", ["update", "latest"])
def test_a_failure_while_handing_over_is_tried_again(
    world: World, service: Service, failure: str
) -> None:
    service.run()
    world.pull = PULL
    world.fail = {failure: ServiceError("down")}
    with pytest.raises(ServiceError):
        service.finish_turn()
    world.fail = {}

    service.run()

    assert world.status_of("p1") == Status.IN_REVIEW
    assert len(world.sessions) == 1


def test_a_deleted_session_is_not_started_again(world: World, service: Service) -> None:
    service.run()
    world.sessions = {}

    service.run()

    assert world.status_of("p1") == Status.BLOCKED
    assert not world.sessions


def test_a_deleted_page_stops_the_agent_and_frees_the_next(
    world: World, service: Service
) -> None:
    service.run()
    world.fail = {"task": PageGone("gone")}
    service.run()
    world.fail = {}
    assert len(world.stopped) == 1

    service.run()

    assert world.status_of("p2") == Status.IN_PROGRESS


@pytest.mark.parametrize("failure", ["comment", "last_message", "failure"])
def test_a_missing_explanation_does_not_hold_up_the_next(
    world: World, service: Service, failure: str, caplog: pytest.LogCaptureFixture
) -> None:
    service.run()
    world.fail = {failure: ServiceError("Notion answered 403")}

    service.finish_turn("error")
    assert world.status_of("p1") == Status.BLOCKED
    assert "403" in caplog.text

    service.run()
    assert world.status_of("p2") == Status.IN_PROGRESS


def test_says_why_the_agent_stopped(world: World, service: Service) -> None:
    world.failed_because = "The 'gpt-x' model is not supported."
    world.says = ""
    service.run()

    service.finish_turn("error")

    (comment,) = world.our_comments
    assert comment == (
        "The agent stopped with an error:\n\n"
        "`The 'gpt-x' model is not supported.`\n\nReply here to continue."
    )


def test_says_why_even_if_the_start_was_noticed_late(
    world: World, service: Service
) -> None:
    world.fail_after = {"start": ServiceError("OpenHands is unreachable")}
    with pytest.raises(ServiceError):
        service.run()
    world.fail_after = {}
    world.failed_because = "Not supported"
    world.failed_at = service.world.now

    service.finish_turn("error")
    service.run()

    assert "`Not supported`" in world.our_comments[0]


def test_an_old_error_is_not_the_reason_for_a_reply(
    world: World, service: Service
) -> None:
    world.failed_because = "Old"
    service.run()
    service.finish_turn("error")
    world.owner_says("Go on")
    service.run()

    service.finish_turn("error")

    assert "`Old`" in world.our_comments[0]
    assert "Old" not in world.our_comments[1]


def test_hides_keys_in_what_the_agent_said_before_an_error(
    world: World, service: Service
) -> None:
    world.says = "Trying\nwith sk-ant-api03-abcdefgh"
    service.run()

    service.finish_turn("error")

    assert "Trying\nwith [hidden]" in world.our_comments[0]


def test_an_error_is_only_the_reason_when_the_agent_failed(
    world: World, service: Service
) -> None:
    world.failed_because = "From an earlier step"
    service.run()

    service.finish_turn("paused")

    assert "earlier" not in world.our_comments[0]


def test_works_and_links_where_the_tool_says(world: World, service: Service) -> None:
    service.tool = Tool("Pi Roam", "https://h/x/p/session", "/home/pi/projects/tasks")
    world.says = "x" * 2 * MAX_QUOTE
    service.run()
    service.finish_turn()

    assert world.started == [("/home/pi/projects/tasks/p1", "Task p1")]
    assert "https://h/x/p/session/" in world.our_comments[0]


@pytest.mark.parametrize(
    ("project", "default", "expected"),
    [
        ("aipet", "Hexrepo", "aipet"),
        ("", "Hexrepo", "Hexrepo"),
        ("aipet", None, ""),  # A tool without projects
    ],
)
def test_starts_a_task_in_its_project(
    world: World, service: Service, project: str, default: str | None, expected: str
) -> None:
    world.add("p1", project=project)
    service.tool = replace(service.tool, default_project=default)
    service.run()

    assert world.projects == [expected]
    is_named = "belongs to the project aipet" in world.messages[0]
    assert is_named == (expected == "aipet")


def test_starts_in_the_same_project_after_a_crash(
    world: World, service: Service
) -> None:
    world.add("p1", project="aipet")
    service.tool = replace(service.tool, default_project="Hexrepo")
    world.fail = {"start": Crash()}
    with pytest.raises(Crash):
        service.run()

    world.fail = {}
    service.run()

    assert world.projects == ["aipet"]
