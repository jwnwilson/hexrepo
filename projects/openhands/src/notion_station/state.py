"""Remembers the current task on disk, so a restart never starts it twice."""

import json
import os
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from notion_station.rules import Run

KEEP_STARTS_FOR = timedelta(days=2)  # Only today's count towards the limit


class StateError(Exception):
    """The saved state can't be trusted, so nothing should start."""


@dataclass(frozen=True)
class State:
    current: Run | None = None
    starts: tuple[datetime, ...] = ()

    def start(self, run: Run) -> "State":
        oldest = run.started_at - KEEP_STARTS_FOR
        kept = tuple(start for start in self.starts if start >= oldest)
        return State(current=run, starts=(*kept, run.started_at))

    def mark_launched(self) -> "State":
        if self.current is None:
            return self
        return replace(self, current=replace(self.current, is_launched=True))

    def finish(self) -> "State":
        return replace(self, current=None)


def _encode(state: State) -> str:
    return json.dumps(asdict(state), default=datetime.isoformat)


def _decode(content: str) -> State:
    saved = json.loads(content)
    run = saved["current"]
    return State(
        current=None
        if run is None
        else Run(
            page_id=str(run["page_id"]),
            title=str(run["title"]),
            conversation_id=str(run["conversation_id"]),
            started_at=datetime.fromisoformat(run["started_at"]),
            is_launched=bool(run["is_launched"]),
        ),
        starts=tuple(datetime.fromisoformat(start) for start in saved["starts"]),
    )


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
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise StateError(
                f"Cannot read {self._file}: {type(error).__name__}"
            ) from None

    def save(self, state: State) -> None:
        """Replace the file in one step, so a crash never leaves half of it."""
        temporary: Path | None = None
        try:
            descriptor, name = tempfile.mkstemp(dir=self._file.parent)
            temporary = Path(name)
            with os.fdopen(descriptor, "w") as file:
                file.write(_encode(state))
                file.flush()
                os.fsync(file.fileno())
            temporary.replace(self._file)
        except OSError as error:
            if temporary:
                temporary.unlink(missing_ok=True)
            raise StateError(
                f"Cannot save {self._file}: {type(error).__name__}"
            ) from None
