"""Which Notion view the tasks come from. The owner can change it on the task board."""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from notion_station.state import StateError, write_whole

logger = logging.getLogger(__name__)

FILE = "view.json"
# For the owner and the group: on the cluster, the board and the service that takes
# tasks are different users
MODE = 0o640


def view_id_in(link: str) -> str | None:
    """The view in the address of a Notion page, such as `...?v=1a2b...`."""
    try:
        parts = urlsplit(link)
        view = parse_qs(parts.query).get("v", [""])[0]
        return str(UUID(view)) if parts.scheme == "https" else None
    except ValueError:
        return None


@dataclass(frozen=True)
class ViewChoice:
    folder: Path
    setting: str  # NOTION_VIEW_ID, for as long as nobody chose another view

    def view_id(self) -> str:
        path = self.folder / FILE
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
        path = self.folder / FILE
        try:
            if json.loads(path.read_text())["instead_of"] != self.setting:
                path.unlink()
        except FileNotFoundError:
            return
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise StateError(f"Cannot clean {path}: {type(error).__name__}") from None

    def save(self, view_id: str) -> None:
        content = json.dumps({"view": view_id, "instead_of": self.setting})
        write_whole(self.folder / FILE, content, MODE)
