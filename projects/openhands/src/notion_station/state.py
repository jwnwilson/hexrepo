"""Remembers on disk what Notion can't, so a restart never does anything twice."""

import hashlib
import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from notion_station.rules import Run

KEEP_STARTS_FOR = timedelta(days=2)  # Only today's count towards the limit


class StateError(Exception):
    """The saved state can't be trusted, so nothing should start."""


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


def _encode(state: State) -> str:
    return json.dumps(asdict(state), default=datetime.isoformat)


def _decode_run(run: Any) -> Run:
    return Run(
        page_id=str(run["page_id"]),
        title=str(run["title"]),
        conversation_id=str(run["conversation_id"]),
        started_at=datetime.fromisoformat(run["started_at"]),
        is_launched=bool(run["is_launched"]),
        message=str(run.get("message", "")),
        is_reply=bool(run.get("is_reply", False)),
    )


def _decode(content: str) -> State:
    saved = json.loads(content)
    run = saved["current"]
    return State(
        current=None if run is None else _decode_run(run),
        starts=tuple(datetime.fromisoformat(start) for start in saved["starts"]),
        # Files from before replies existed have no records
        records={
            str(page_id): Record(tuple(map(str, known["seen"])), str(known["digest"]))
            for page_id, known in saved.get("records", {}).items()
        },
        names={str(key): str(name) for key, name in saved.get("names", {}).items()},
    )


def write_whole(path: Path, content: str, mode: int = 0o600) -> None:
    """Replaces the file in one step, so a crash never leaves half of it."""
    temporary: Path | None = None
    try:
        descriptor, name = tempfile.mkstemp(dir=path.parent)
        temporary = Path(name)
        with os.fdopen(descriptor, "w") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        temporary.chmod(mode)
        temporary.replace(path)
    except OSError as error:
        if temporary:
            temporary.unlink(missing_ok=True)
        raise StateError(f"Cannot save {path}: {type(error).__name__}") from None


class Store:
    def __init__(self, folder: Path) -> None:
        self._file = folder / "state.json"
        self._switch = folder / "on"

    def is_switched_on(self) -> bool:
        return self._switch.exists()

    def load(self) -> State:
        try:
            return _decode(self._file.read_text())
        except FileNotFoundError:
            return State()
        except (OSError, AttributeError, KeyError, TypeError, ValueError) as error:
            raise StateError(
                f"Cannot read {self._file}: {type(error).__name__}"
            ) from None

    def save(self, state: State) -> None:
        write_whole(self._file, _encode(state))
