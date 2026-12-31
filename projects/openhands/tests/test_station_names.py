"""Conversations are named after their task: its ID in Notion, then its title."""

from dataclasses import replace

import pytest
from fake_notion import FakeNotion
from station_world import NOW, Service, World

from notion_station.calls import ServiceError
from notion_station.notion import Status
from notion_station.rules import Task


@pytest.mark.parametrize(
    ("task_id", "title", "expected"),
    [
        ("HEX-7", "Fix the footer", "HEX-7 - Fix the footer"),
        ("", "Fix the footer", "Fix the footer"),  # Without the column in Notion
        ("HEX-7", " ", "HEX-7"),
        ("", "", "Untitled task"),
        ("7", "Fix\nthe footer", "7 - Fix the footer"),
        ("HEX-7", "x" * 300, "HEX-7 - " + "x" * 192),  # Longer ones are refused
    ],
)
def test_joins_the_id_and_the_title(task_id: str, title: str, expected: str) -> None:
    task = Task("p1", title, Status.TO_DO, NOW, None, task_id)

    assert task.name == expected


def test_reads_the_id_from_any_column_of_that_kind() -> None:
    notion = FakeNotion()
    number = {"type": "unique_id", "unique_id": {"prefix": "HEX", "number": 7}}
    page_id = notion.add(1, "To Do", Number=number)

    (task,) = notion.board().tasks()

    assert task.task_id == notion.board().task(page_id).task_id == "HEX-7"


@pytest.fixture
def named(world: World, service: Service) -> Service:
    """p1 is In Review, in a conversation from before names existed."""
    world.add("p1", Status.IN_REVIEW, conversation_id="c", task_id="HEX-1")
    world.sessions = {"c": "finished"}
    world.set_status("p2", Status.BACKLOG)
    service.run()
    return service


def test_starts_with_the_name(world: World, service: Service) -> None:
    world.add("p1", task_id="HEX-1")

    service.run()

    assert [title for _, title in world.started] == ["HEX-1 - Task p1"]


def test_names_a_conversation_once(world: World, named: Service) -> None:
    named.run()

    assert world.names_given == [("c", "HEX-1 - Task p1")]


def test_follows_a_new_title_even_while_the_agent_works(
    world: World, service: Service
) -> None:
    service.run()
    service.run()
    (conversation,) = world.sessions
    world.tasks_by_id["p1"] = replace(world.tasks_by_id["p1"], title="Shorter")

    service.run()

    expected = [(conversation, "Task p1"), (conversation, "Shorter")]
    assert world.names_given == expected


def test_tries_again_when_the_name_was_not_saved(world: World, named: Service) -> None:
    """And it must not hold up the work."""
    world.fail = {"rename": ServiceError("down")}
    world.tasks_by_id["p1"] = replace(world.tasks_by_id["p1"], title="New")
    world.owner_says("Make it blue")
    named.run()
    assert "Make it blue" in world.messages[-1]

    world.fail = {}
    named.run()

    assert world.names_given[-1] == ("c", "HEX-1 - New")


def test_does_not_keep_asking_about_a_deleted_conversation(
    world: World, service: Service
) -> None:
    world.add("p1", Status.IN_REVIEW, conversation_id="gone")
    world.set_status("p2", Status.BACKLOG)
    service.run()
    world.fail = {"rename": AssertionError("asked again")}

    service.run()


def test_a_paused_server_renames_nothing(world: World, named: Service) -> None:
    named.switch(is_on=False)
    world.tasks_by_id["p1"] = replace(world.tasks_by_id["p1"], title="New")

    named.run()

    assert len(world.names_given) == 1


def test_one_that_fails_does_not_stop_the_others(
    world: World, named: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    for page_id in ("p1", "p2"):
        world.add(page_id, Status.BLOCKED, conversation_id=page_id)
        world.sessions[page_id] = "finished"
    rename = world.rename

    def fails_for_p1(conversation_id: str, title: str) -> None:
        if conversation_id == "p1":
            raise ServiceError("refused")
        rename(conversation_id, title)

    monkeypatch.setattr(world, "rename", fails_for_p1)
    named.run()

    assert world.names_given[-1] == ("p2", "Task p2")


def test_keeps_the_owners_name_when_a_task_comes_back(
    world: World, named: Service
) -> None:
    task = world.tasks_by_id.pop("p1")  # Such as to the backlog, or another view
    named.run()
    world.tasks_by_id["p1"] = task

    named.run()

    assert len(world.names_given) == 1


def test_a_copy_of_a_task_does_not_rename_its_conversation(
    world: World, named: Service
) -> None:
    world.add("p3", Status.BLOCKED, conversation_id="c", task_id="HEX-3")

    named.run()

    assert world.names_given == [("c", "HEX-1 - Task p1")]
