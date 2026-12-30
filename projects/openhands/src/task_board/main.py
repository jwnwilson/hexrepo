"""Serves the task board's API. Runs apart from OpenHands, because it holds the
Notion token, which the agent must not get."""

import logging
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import uvicorn

from notion_station.board import NOT_SET_UP, VIEW_UNKNOWN, Json, handle, problem
from notion_station.notion import Board
from notion_station.service import notion_client, setting
from notion_station.state import StateError, Store
from notion_station.view import ViewChoice
from task_board.api import create_app

PORT = 8010
SYSTEMD_SOCKET = 3  # The number systemd always gives the first one
NOTION_TIMEOUT_SECONDS = 15  # Someone is waiting
SETTINGS_FOLDER = Path("/etc/notion")

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False)
    database_id: str
    view_id: str


def _read(folder: Path, name: str) -> str:
    """From systemd on Hetzner, and from a mounted secret on the cluster."""
    return os.environ.get(name) or (folder / name).read_text().strip()


def read_settings(folder: Path) -> Settings | None:
    names = ("NOTION_TOKEN", "NOTION_DATABASE_ID", "NOTION_VIEW_ID")
    try:
        token, database_id, view_id = (_read(folder, name) for name in names)
    except FileNotFoundError:
        return None
    except OSError as error:
        logger.error("Can't read the Notion settings: %s", type(error).__name__)
        return None
    return Settings(token, database_id, view_id)


@lru_cache(maxsize=1)
def board_for(settings: Settings) -> Board:
    """Kept, because a new one asks Notion for its own IDs first."""
    return Board(
        notion_client(settings.token, NOTION_TIMEOUT_SECONDS),
        settings.database_id,
        settings.view_id,
    )


def answerer(
    settings_folder: Path, state_folder: Path, view_folder: Path
) -> Callable[[object], Json]:
    is_on = Store(state_folder).is_switched_on

    def answer(request: object) -> Json:
        # Each time, so that a new secret on the cluster works without a restart
        settings = read_settings(settings_folder)
        if settings is None:
            return problem("unavailable", NOT_SET_UP)
        choice = ViewChoice(view_folder, settings.view_id)
        chosen = settings
        try:
            choice.forget_replaced()
            chosen = replace(settings, view_id=choice.view_id())
        except StateError as error:
            logger.error("%s", error)
            # Choosing a view writes the file again
            if not (isinstance(request, dict) and request.get("do") == "view"):
                return problem("unavailable", VIEW_UNKNOWN)
        now, board = datetime.now(UTC), board_for(chosen)
        return handle(request, board, is_on, now, "OpenHands", choice.save)

    return answer


def listener(environment: Mapping[str, str]) -> dict[str, Any]:
    if environment.get("LISTEN_FDS"):
        return {"fd": SYSTEMD_SOCKET}
    # Only pods can reach it, and the network policy only lets the login in
    return {"host": "0.0.0.0", "port": PORT}


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    state = setting("STATE_DIRECTORY")
    view = os.environ.get("VIEW_DIRECTORY") or state
    answer = answerer(SETTINGS_FOLDER, Path(state), Path(view))
    app = create_app(answer, origin=f"https://{setting('UI_HOST')}")
    uvicorn.run(app, **listener(os.environ), access_log=False, server_header=False)


if __name__ == "__main__":
    main()
