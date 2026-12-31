"""Only a task that asks for a sandbox gets one."""

from typing import Any

import pytest
from fake_notion import FakeNotion
from helper_world import Service, World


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
