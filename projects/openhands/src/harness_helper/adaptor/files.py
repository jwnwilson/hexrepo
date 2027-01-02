"""What is remembered on disk: the state of tasks, approvals and the chosen view."""

import json
import logging
import os
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from harness_helper.domain.errors import StateError
from harness_helper.domain.models import Look, Run
from harness_helper.domain.projects import tidy
from harness_helper.domain.state import Record, State, Wait

logger = logging.getLogger(__name__)

VIEW_FILE = "view.json"
PROJECT_FILE = "default-project"
# For the owner and the group: on the cluster, the board and the service that takes
# tasks are different users
SHARED_MODE = 0o640


@dataclass(frozen=True)
class ViewChoice:
    """Which Notion view the tasks come from. The owner can change it on the task
    board."""

    folder: Path
    setting: str  # NOTION_VIEW_ID, for as long as nobody chose another view

    def view_id(self) -> str:
        path = self.folder / VIEW_FILE
        try:
            saved = json.loads(path.read_text())
            # Someone changed the setting later, so that is the latest wish
            if saved["instead_of"] != self.setting:
                return self.setting
            return str(UUID(saved["view"]))
        except FileNotFoundError:
            return self.setting
        # Not the setting instead: that view may be another tool's by now
        except (OSError, AttributeError, KeyError, TypeError, ValueError) as error:
            raise StateError(f"Cannot read {path}: {type(error).__name__}") from None

    def view_id_for(self, request: object) -> str:
        """For one request of a task board."""
        try:
            self.forget_replaced()
            return self.view_id()
        except StateError as error:
            # Choosing a view writes the file again, so that must always work
            if isinstance(request, dict) and request.get("do") == "view":
                logger.error("%s", error)
                return self.setting
            raise

    def forget_replaced(self) -> None:
        """Or an older choice would return with an older setting."""
        path = self.folder / VIEW_FILE
        try:
            if json.loads(path.read_text())["instead_of"] != self.setting:
                path.unlink()
        except FileNotFoundError:
            return
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise StateError(f"Cannot clean {path}: {type(error).__name__}") from None

    def save(self, view_id: str) -> None:
        content = json.dumps({"view": view_id, "instead_of": self.setting})
        write_whole(self.folder / VIEW_FILE, content, SHARED_MODE)


@dataclass(frozen=True)
class ProjectChoice:
    """Where tasks go that have no project in Notion."""

    folder: Path
    fallback: str  # Until the owner chooses one

    def default(self) -> str:
        path = self.folder / PROJECT_FILE
        try:
            return tidy(path.read_text()) or self.fallback
        except FileNotFoundError:
            return self.fallback
        except (OSError, ValueError) as error:
            # Tasks matter more than where their sessions are listed
            logger.error("Cannot read %s: %s", path, type(error).__name__)
            return self.fallback

    def save(self, name: str) -> None:
        write_whole(self.folder / PROJECT_FILE, name)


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


def _encode(state: State) -> str:
    return json.dumps(asdict(state), default=datetime.isoformat)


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
        sandboxes={
            str(conversation): str(page_id)
            for conversation, page_id in saved.get("sandboxes", {}).items()
        },
        waits={
            str(page_id): Wait(
                datetime.fromisoformat(wait["since"]), int(wait["checks"])
            )
            for page_id, wait in saved.get("waits", {}).items()
        },
    )


def _decode_run(run: Any) -> Run:
    return Run(
        page_id=str(run["page_id"]),
        title=str(run["title"]),
        conversation_id=str(run["conversation_id"]),
        started_at=datetime.fromisoformat(run["started_at"]),
        is_launched=bool(run["is_launched"]),
        message=str(run.get("message", "")),
        is_reply=bool(run.get("is_reply", False)),
        project=str(run.get("project", "")),
        needs_sandbox=bool(run.get("needs_sandbox", False)),
        is_check=bool(run.get("is_check", False)),
    )


class FileStore:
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
        write_whole(self._file, _encode(state), SHARED_MODE)


def _decode_look(look: Any) -> Look:
    version = look["version"]
    link = version[0] if version else None  # For files from before it was saved
    if version is not None:
        shown, url, head = version
        version = (shown, url, head)
    return Look(
        version,
        frozenset(map(str, look["comments"])),
        link=look.get("link", link),
        is_away=bool(look.get("is_away", False)),
    )


class FileLooks:
    def __init__(self, folder: Path) -> None:
        self._file = folder / "approvals.json"

    def load(self) -> Mapping[str, Look]:
        try:
            saved = json.loads(self._file.read_text())
            return {str(page): _decode_look(look) for page, look in saved.items()}
        except FileNotFoundError:
            return {}
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            # Safe to forget: the owner is asked to look and approve again
            logger.error("Forgot %s: %s", self._file, type(error).__name__)
            return {}
        except OSError as error:
            name = type(error).__name__
            raise StateError(f"Cannot read {self._file}: {name}") from None

    def save(self, looks: Mapping[str, Look]) -> None:
        content = {
            page: {
                "version": look.version,
                "comments": sorted(look.comments),
                "link": look.link,
                "is_away": look.is_away,
            }
            for page, look in looks.items()
        }
        try:
            write_whole(self._file, json.dumps(content))
        except StateError:
            # An old record could approve code that changed and then changed back
            self._file.unlink(missing_ok=True)
            raise
