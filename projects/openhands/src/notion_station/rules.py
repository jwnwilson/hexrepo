"""Decides what happens to a task next. No network or files here."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum, auto

MAX_TASKS_PER_DAY = 3
TIME_LIMIT = timedelta(minutes=90)  # For each turn
# Two minutes, plus one because Notion rounds edit times down to the minute
SETTLE_TIME = timedelta(minutes=3)
# Until then, the status may still be about the previous turn
START_GRACE = timedelta(minutes=1)
MINUTES = int(TIME_LIMIT.total_seconds() // 60)

BLOCKED_REASONS = {
    "error": "The agent stopped with an error.",
    "stuck": "The agent got stuck repeating itself.",
    "paused": "The session was paused in OpenHands.",
    "waiting_for_confirmation": "The agent is waiting for you in OpenHands.",
    "deleting": "The session was deleted in OpenHands.",
}

NOT_CONTINUED = "OpenHands would not take your reply. Please send it again."


@dataclass(frozen=True)
class Task:
    page_id: str
    title: str
    status: str
    edited_at: datetime
    conversation_id: str | None


@dataclass(frozen=True)
class Comment:
    id: str
    text: str
    is_ours: bool


@dataclass(frozen=True)
class Run:
    """One turn of the agent. Saved before anything starts."""

    page_id: str
    title: str
    conversation_id: str
    started_at: datetime
    is_launched: bool
    message: str = ""
    is_reply: bool = False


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


def _next_step_for_unsent_reply(status: str, is_late: bool) -> Decision:
    if is_late:
        return Decision(Step.BLOCK, NOT_CONTINUED)
    # Someone else's turn has to end first
    return Decision(Step.WAIT if status == "running" else Step.LAUNCH)


def next_step(run: Run, status: str | None, now: datetime) -> Decision:
    """`status` is what OpenHands reports, or None if it has no such session."""
    is_late = now - run.started_at >= TIME_LIMIT
    if status is None and run.is_launched:
        return Decision(Step.BLOCK, BLOCKED_REASONS["deleting"])
    if status is None and is_late:
        return Decision(Step.BLOCK, "OpenHands would not start the session.")
    if status is None:
        return Decision(Step.BLOCK if run.is_reply else Step.LAUNCH, NOT_CONTINUED)
    if not run.is_launched:
        return _next_step_for_unsent_reply(status, is_late)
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


def new_replies(
    comments: Iterable[Comment], seen: Collection[str] | None
) -> tuple[Comment, ...]:
    """What the owner wrote and the agent hasn't had. `seen` is None without a record.

    Goes by ID, because Notion's times are too coarse to put comments in order.
    """
    everything = tuple(comments)
    if seen is None:
        ours = [at for at, comment in enumerate(everything) if comment.is_ours]
        everything, seen = everything[ours[-1] + 1 if ours else 0 :], ()
    return tuple(c for c in everything if not c.is_ours and c.id not in seen)


def may_start(starts: Iterable[datetime], now: datetime) -> bool:
    today = sum(1 for start in starts if start.date() == now.date())
    return today < MAX_TASKS_PER_DAY


def branch_name(page_id: str) -> str:
    return f"agent/notion-{page_id.replace('-', '').lower()}"
