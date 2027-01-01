"""Only a task that asks for a sandbox gets one."""

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from fake_notion import FakeNotion
from helper_world import PULL, Service, World

from harness_helper.domain.errors import NoSandbox, ServiceError
from harness_helper.domain.models import Status
from harness_helper.domain.prompts import NO_ROOM, NO_ROOM_IN_PROJECT


@pytest.mark.parametrize(
    ("columns", "expected"),
    [
        ({"Sandbox": {"type": "checkbox", "checkbox": True}}, True),
        ({"Sandbox": {"type": "checkbox", "checkbox": False}}, False),
        ({}, False),
        ({"Sandbox": {"type": "select", "select": {"name": "Yes"}}}, False),
    ],
    ids=["ticked", "unticked", "no such column", "another type"],
)
def test_reads_the_checkbox(columns: dict[str, Any], expected: bool) -> None:
    notion = FakeNotion()
    notion.add(1, "To Do", **columns)

    assert [task.needs_sandbox for task in notion.board().tasks()] == [expected]


@pytest.mark.parametrize("needs_sandbox", [True, False])
def test_tells_the_agent_whether_to_start_one(
    world: World, service: Service, needs_sandbox: bool
) -> None:
    world.add("p1", needs_sandbox=needs_sandbox)
    service.run()

    assert ("requires a sandbox" in world.messages[0]) is needs_sandbox
    assert ("Don't start a sandbox" in world.messages[0]) is not needs_sandbox


def test_waits_in_to_do_until_a_sandbox_is_free(world: World, service: Service) -> None:
    del world.tasks_by_id["p2"]
    world.add("p1", needs_sandbox=True)
    world.has_room = False

    service.run()
    service.run()
    assert world.status_of("p1") == Status.TO_DO
    assert world.our_comments == [NO_ROOM]

    world.has_room = True
    service.run()
    assert world.status_of("p1") == Status.IN_PROGRESS
    assert world.in_sandbox == [world.tasks_by_id["p1"].conversation_id]


@pytest.mark.parametrize("can_tell", [True, False])
def test_other_tasks_go_ahead(world: World, service: Service, can_tell: bool) -> None:
    world.add("p1", needs_sandbox=True)
    world.has_room = False
    if not can_tell:
        world.fail = {"has_free_sandbox": ServiceError("no answer")}

    service.run()

    assert (world.status_of("p1"), world.status_of("p2")) == ("To Do", "In Progress")
    assert (NO_ROOM in world.our_comments) is can_tell


def test_shows_which_tasks_wait(world: World, service: Service) -> None:
    service.tool = replace(service.tool, default_project="Hexrepo")
    world.sandbox_only = {"Friends"}
    world.add("p3", needs_sandbox=True)
    world.add("p4", project="Friends")
    world.add("p5", Status.BLOCKED, needs_sandbox=True)
    world.has_room = False

    # Also while p1 is worked on
    for _ in range(2):
        service.run()
        assert world.status_of("p1") == Status.IN_PROGRESS
        assert world.shown_waiting == ["p3", "p4"]

    world.has_room = True
    for question in ("has_free_sandbox", "is_sandbox_only", "show_waiting"):
        world.fail = {question: ServiceError("no answer")}
        service.run()
        assert world.shown_waiting == ["p3", "p4"]

    world.fail = {}
    service.run()
    assert world.shown_waiting == []

    world.has_room = False
    service.run()
    service.switch(is_on=False)
    service.run()
    assert world.shown_waiting == []


def test_always_uses_one_in_a_project_that_allows_nothing_else(
    world: World, service: Service
) -> None:
    service.tool = replace(service.tool, default_project="Hexrepo")
    world.sandbox_only = {"Hexrepo"}
    world.add("p2", project="aipet")
    world.has_room = False

    service.run()
    service.run()
    # Unticking wouldn't help, so the comment doesn't say so
    assert world.our_comments == [NO_ROOM_IN_PROJECT]
    assert (world.status_of("p1"), world.status_of("p2")) == ("To Do", "In Progress")
    assert world.in_sandbox == []

    service.finish_turn()
    world.set_status("p2", Status.DONE)
    world.has_room = True
    service.run()
    service.run()
    assert world.in_sandbox == [world.tasks_by_id["p1"].conversation_id]
    assert "requires a sandbox" in world.messages[-1]


def test_waits_if_nobody_can_tell_what_its_project_allows(
    world: World, service: Service
) -> None:
    world.fail = {"is_sandbox_only": ServiceError("no answer")}
    service.run()
    assert world.status_of("p1") == Status.TO_DO
    assert world.our_comments == []

    world.fail = {}
    service.run()
    assert world.status_of("p1") == Status.IN_PROGRESS


def test_reads_whether_it_is_archived() -> None:
    notion = FakeNotion()
    page = notion.add(1, "Blocked", is_archived=True)

    assert notion.board().task(page).is_archived


def test_waits_again_if_someone_takes_the_sandbox_first(
    world: World, service: Service
) -> None:
    world.add("p1", needs_sandbox=True)
    world.fail = {"start": NoSandbox("taken")}
    service.run()
    assert world.status_of("p1") == Status.TO_DO

    world.fail = {}
    world.has_room = False
    service.run()
    assert (world.status_of("p1"), world.status_of("p2")) == ("To Do", "In Progress")
    assert NO_ROOM in world.our_comments


@pytest.fixture
def in_review(world: World, service: Service) -> World:
    """One task with a sandbox, whose pull request waits for the owner."""
    del world.tasks_by_id["p2"]
    world.add("p1", needs_sandbox=True)
    service.run()
    world.pull = PULL
    service.finish_turn()
    service.run()
    assert world.status_of("p1") == Status.IN_REVIEW
    assert len(world.in_sandbox) == 1
    return world


def test_gives_the_sandbox_back_once_it_is_merged(
    in_review: World, service: Service
) -> None:
    in_review.approved = True
    service.run()
    in_review.fail = {"release": ServiceError("no answer")}
    service.run()
    assert len(in_review.in_sandbox) == 1

    in_review.fail = {}
    service.run()
    service.run()
    assert in_review.in_sandbox == []


@pytest.mark.parametrize(
    "change",
    [
        lambda world: world.set_status("p1", Status.BACKLOG),
        lambda world: world.add("p1", Status.BLOCKED),  # Without its conversation
        lambda world: world.tasks_by_id.update(
            p1=replace(world.tasks_by_id["p1"], is_archived=True)
        ),
    ],
    ids=["put away", "another conversation", "archived"],
)
def test_gives_the_sandbox_back_when_the_owner_drops_it(
    in_review: World, service: Service, change: Callable[[World], None]
) -> None:
    change(in_review)
    service.run()
    assert in_review.in_sandbox == []


def test_starting_again_takes_a_new_sandbox(in_review: World, service: Service) -> None:
    (old,) = in_review.in_sandbox
    in_review.set_status("p1", Status.TO_DO)
    service.run()
    (new,) = in_review.in_sandbox
    assert new != old
