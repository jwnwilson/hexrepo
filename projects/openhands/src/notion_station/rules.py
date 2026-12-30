"""Decides what happens to a task next. No network or files here."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum, auto

MAX_TASKS_PER_DAY = 3
TIME_LIMIT = timedelta(minutes=45)
MINUTES = int(TIME_LIMIT.total_seconds() // 60)

BLOCKED_REASONS = {
    "error": "The agent stopped with an error.",
    "stuck": "The agent got stuck repeating itself.",
    "paused": "The session was paused in OpenHands.",
    "waiting_for_confirmation": "The agent is waiting for you in OpenHands.",
    "deleting": "The session was deleted in OpenHands.",
}


@dataclass(frozen=True)
class Task:
    page_id: str
    title: str


@dataclass(frozen=True)
class Run:
    """One attempt at a task. Saved before anything starts."""

    page_id: str
    title: str
    conversation_id: str
    started_at: datetime
    is_launched: bool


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


def next_step(run: Run, status: str | None, now: datetime) -> Decision:
    """`status` is what OpenHands reports, or None if it has no such session."""
    is_late = now - run.started_at >= TIME_LIMIT
    if status is None and run.is_launched:
        return Decision(Step.BLOCK, BLOCKED_REASONS["deleting"])
    if status is None and is_late:
        return Decision(Step.BLOCK, "OpenHands would not start the session.")
    if status is None:
        return Decision(Step.LAUNCH)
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


def may_start(starts: Iterable[datetime], now: datetime) -> bool:
    today = sum(1 for start in starts if start.date() == now.date())
    return today < MAX_TASKS_PER_DAY


def branch_name(page_id: str) -> str:
    return f"agent/notion-{page_id.replace('-', '').lower()}"
