"""When an agent looks again at a task that waits for its owner.

It may be able to go on by itself. Otherwise its message reminds the owner.
"""

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta

from harness_helper.domain.state import Wait

# After it began to wait. Then never again until the owner answers, because each check
# is billed and adds a comment
CHECK_AFTER = (timedelta(days=1), timedelta(days=3), timedelta(days=7))


def keep_waits(
    waits: Mapping[str, Wait],
    waiting: Iterable[str],
    current: str | None,
    now: datetime,
) -> dict[str, Wait]:
    """Of the tasks that wait now, and the one that a check is looking at."""
    kept = {page: wait for page, wait in waits.items() if page == current}
    return {**kept, **{page: waits.get(page, Wait(now)) for page in waiting}}


def is_due(wait: Wait, now: datetime) -> bool:
    is_left = wait.checks < len(CHECK_AFTER)
    return is_left and now - wait.since >= CHECK_AFTER[wait.checks]


def after_check(wait: Wait, now: datetime) -> Wait:
    """One check makes up for all that were missed, such as while tasks were paused."""
    return replace(wait, checks=sum(now - wait.since >= after for after in CHECK_AFTER))
