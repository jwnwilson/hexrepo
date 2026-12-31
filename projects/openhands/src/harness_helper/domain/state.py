"""Remembers on disk what Notion can't, so a restart never does anything twice."""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from harness_helper.domain.models import Run

KEEP_STARTS_FOR = timedelta(days=2)  # Only today's count towards the limit


@dataclass(frozen=True)
class Record:
    """What the agent already knows about a task."""

    seen: tuple[str, ...]  # Comment IDs
    digest: str  # Of the title and text


def digest(title: str, text: str) -> str:
    return hashlib.sha256(f"{title}\n{text}".encode()).hexdigest()


@dataclass(frozen=True)
class State:
    current: Run | None = None
    starts: tuple[datetime, ...] = ()  # Of new tasks, not replies
    records: Mapping[str, Record] = field(default_factory=dict)
    names: Mapping[str, str] = field(default_factory=dict)  # Given to conversations

    def start(self, run: Run, record: Record | None) -> "State":
        oldest = run.started_at - KEEP_STARTS_FOR
        kept = tuple(start for start in self.starts if start >= oldest)
        starts = kept if run.is_reply else (*kept, run.started_at)
        started = replace(self, current=run, starts=starts)
        return started.remember(run.page_id, record) if record else started

    def remember(self, page_id: str, record: Record) -> "State":
        return replace(self, records={**self.records, page_id: record})

    def forget(self, page_id: str) -> "State":
        kept = {page: known for page, known in self.records.items() if page != page_id}
        return replace(self, records=kept)

    def mark_launched(self, now: datetime) -> "State":
        if self.current is None:
            return self
        run = replace(self.current, is_launched=True, started_at=now)
        return replace(self, current=run)

    def finish(self) -> "State":
        return replace(self, current=None)
