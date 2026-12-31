"""OpenHands and Pi Roam on one task, because a view can show it to both by mistake."""

from pathlib import Path
from typing import Any

import pytest
from fake_notion import NOW, FakeNotion, id_of
from helper_world import PASS, PULL, TOOL, World

from harness_helper.adaptor.files import FileStore
from harness_helper.domain.models import PI_ROAM, Checks, Tool
from harness_helper.domain.state import Record, State
from harness_helper.domain.task_runner import TaskRunner

PASSES = 12
ROAM = Tool(PI_ROAM, "https://roam.example.com/x/hexrepo.agent-tasks/session", "/t")
LINK = f"{TOOL.conversation_url}/00000000-0000-4000-8000-000000000001"


class Side:
    """One tool, with its own connection, sessions and records."""

    def __init__(self, notion: FakeNotion, tool: Tool, user: str, folder: Path) -> None:
        folder.mkdir()
        (folder / "on").touch()
        self.world, self.store = World(), FileStore(folder)
        self._notion, self._tool, self._user = notion, tool, user

    def run(self, number: int) -> None:
        """The fake always answers "bot" for our own ID, so that is swapped in."""
        self._rename(self._user, "bot")
        self.world.end_turn()
        self.world.now = NOW + number * 3 * PASS
        services: Any = self.world
        board = self._notion.board(self._tool.name)
        TaskRunner(
            board, services, services, self.store, self._tool, self.world.now
        ).run_pass()
        self._rename("bot", self._user)

    def _rename(self, old: str, new: str) -> None:
        for comments in self._notion.comments.values():
            for comment in comments:
                if comment["created_by"]["id"] == old:
                    comment["created_by"]["id"] = new


def run_both(notion: FakeNotion, folder: Path, **values: Any) -> tuple[Side, Side]:
    roam = Side(notion, ROAM, "roam-bot", folder / "roam")
    openhands = Side(notion, TOOL, "openhands-bot", folder / "openhands")
    for side in (roam, openhands):
        for name, value in values.items():
            setattr(side.world, name, value)
    # It started that conversation, so it has a record of the task
    openhands.world.sessions = {LINK.rsplit("/", 1)[1]: "finished"}
    openhands.store.save(State().remember(id_of(1), Record((), "")))
    for number in range(PASSES):
        roam.run(number)
        openhands.run(number)
    return roam, openhands


def test_a_failed_check_is_said_once(tmp_path: Path) -> None:
    notion = FakeNotion()
    page = notion.add(1, "In Review", pull=PULL.url, conversation=LINK)

    sides = run_both(
        notion, tmp_path, pull=PULL, approved=True, check_result=Checks.FAILED
    )

    assert [side.world.messages for side in sides] == [[], []]
    assert len(notion.comments[page]) == 1


def test_an_answer_that_looks_like_an_approval_is_not_lost(tmp_path: Path) -> None:
    """The other tool may say that the conversation isn't there before it is read."""
    notion = FakeNotion()
    page = notion.add(1, "Blocked", conversation=LINK)
    notion.say(page, "Approved", by="ana")

    _, openhands = run_both(notion, tmp_path)

    assert ["Approved" in text for text in openhands.world.messages] == [True]


@pytest.mark.parametrize("conversation", [None, LINK])
def test_a_reply_is_answered_and_does_not_hold_up_other_tasks(
    tmp_path: Path, conversation: str | None
) -> None:
    notion = FakeNotion()
    page = notion.add(1, "Blocked", conversation=conversation)
    notion.say(page, "Use blue", by="ana")
    waiting = notion.add(2, "To Do", "Other work")

    _, openhands = run_both(notion, tmp_path)

    # At most one from each tool, and what the agent said
    assert len(notion.comments[page]) <= 1 + 3
    assert notion.status_of(waiting) != "To Do"
    has_reply = any("Use blue" in text for text in openhands.world.messages)
    assert has_reply is (conversation is not None)
