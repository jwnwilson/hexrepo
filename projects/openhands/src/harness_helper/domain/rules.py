"""Decides what happens to a task next. No network or files here."""

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum, auto
from urllib.parse import urlsplit
from uuid import UUID

from harness_helper.domain.models import CONVERSATION_PATHS, Comment, Run, Task
from harness_helper.domain.prompts import elsewhere, failed

MAX_TASKS_PER_DAY = 10
TIME_LIMIT = timedelta(minutes=90)  # For each turn
# Two minutes, plus one because Notion rounds edit times down to the minute
SETTLE_TIME = timedelta(minutes=3)
# Until then, the status may still be about the previous turn
START_GRACE = timedelta(minutes=1)
TASK_BRANCH = "agent/notion-"
APPROVALS = frozenset({"approve", "approved"})
MINUTES = int(TIME_LIMIT.total_seconds() // 60)

BLOCKED_REASONS = {
    "error": failed(""),  # The runner adds why
    "stuck": "The agent got stuck repeating itself.",
    "paused": "The session was paused in {tool}.",
    "waiting_for_confirmation": "The agent is waiting for you in {tool}.",
    "deleting": "The session was deleted in {tool}.",
}

NOT_STARTED = "{tool} would not start the session."
NOT_CONTINUED = "{tool} would not take your reply. Please send it again."
NOT_CHECKED = "{tool} would not let the agent look at this again."


class Step(Enum):
    WAIT = auto()
    LAUNCH = auto()
    DELIVER = auto()
    STOP = auto()
    BLOCK = auto()


@dataclass(frozen=True)
class Decision:
    step: Step
    reason: str = ""


def next_step(run: Run, status: str | None, now: datetime, tool_name: str) -> Decision:
    """`status` is what the tool reports, or None if it has no such session."""
    decision = _next_step(run, status, now)
    return replace(decision, reason=decision.reason.format(tool=tool_name))


def _next_step_for_unsent_reply(status: str, is_late: bool, reason: str) -> Decision:
    if is_late:
        return Decision(Step.BLOCK, reason)
    # Someone else's turn has to end first
    return Decision(Step.WAIT if status == "running" else Step.LAUNCH)


def _next_step(run: Run, status: str | None, now: datetime) -> Decision:
    is_late = now - run.started_at >= TIME_LIMIT
    not_sent = NOT_CHECKED if run.is_check else NOT_CONTINUED
    if status is None and run.is_launched:
        return Decision(Step.BLOCK, BLOCKED_REASONS["deleting"])
    if status is None and is_late:
        return Decision(Step.BLOCK, NOT_STARTED)
    if status is None:
        return Decision(Step.BLOCK if run.is_reply else Step.LAUNCH, not_sent)
    if not run.is_launched:
        return _next_step_for_unsent_reply(status, is_late, not_sent)
    has_ended = status == "finished" or status in BLOCKED_REASONS
    if has_ended and now - run.started_at < START_GRACE:
        return Decision(Step.WAIT)
    if status == "finished":
        return Decision(Step.DELIVER)
    too_long = f"Stopped after the {MINUTES} minutes allowed."
    if status == "paused" and is_late:
        return Decision(Step.BLOCK, too_long)
    if status in BLOCKED_REASONS:
        return Decision(Step.BLOCK, BLOCKED_REASONS[status])
    if is_late:
        return Decision(Step.STOP, too_long)
    return Decision(Step.WAIT)


def is_settled(task: Task, now: datetime) -> bool:
    return now - task.edited_at >= SETTLE_TIME


def is_of_another_tool(task: Task, tool_name: str) -> bool:
    """Goes by the path, because a server can move to another address."""
    try:
        path = urlsplit(task.conversation or "").path.rstrip("/")
    except ValueError:
        return False
    folder = path.rpartition("/")[0]
    others = (path for name, path in CONVERSATION_PATHS.items() if name != tool_name)
    return folder in others


def is_approval(text: str) -> bool:
    """Only the word itself, because anything more may be a condition."""
    return text.strip().rstrip(".!").casefold() in APPROVALS


def new_replies(
    comments: Iterable[Comment], seen: Collection[str] | None, *, is_in_review: bool
) -> tuple[Comment, ...]:
    """What the owner wrote and the agent hasn't had. `seen` is None without a record.

    Goes by ID, because Notion's times are too coarse to put comments in order.
    Leaves out approvals, which the approver acts on. The same word after a question
    from the agent is an answer.
    """
    everything = tuple(comments)
    # A note that the conversation is in another tool answers nothing
    ours = [
        at
        for at, comment in enumerate(everything)
        if comment.is_ours and comment.text != elsewhere(comment.signed)
    ]
    after_ours = ours[-1] + 1 if ours else 0
    first, known = (after_ours, frozenset()) if seen is None else (0, frozenset(seen))
    return tuple(
        comment
        for at, comment in enumerate(everything)
        if at >= first
        and not comment.is_ours
        and comment.id not in known
        and not (is_approval(comment.text) and (is_in_review or at < after_ours))
    )


def may_start(starts: Iterable[datetime], now: datetime) -> bool:
    today = sum(1 for start in starts if start.date() == now.date())
    return today < MAX_TASKS_PER_DAY


def branch_name(page_id: str) -> str:
    return f"{TASK_BRANCH}{page_id.replace('-', '').lower()}"


def page_id_of(branch: str) -> str | None:
    """The task whose own branch this is, if any."""
    found = re.fullmatch(rf"{TASK_BRANCH}([0-9a-f]{{32}})", branch)
    return str(UUID(found[1])) if found else None
