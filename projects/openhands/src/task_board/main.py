"""Serves the task board's API. Runs apart from OpenHands, because it holds the
Notion token, which the agent must not get."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import uvicorn

from notion_station.board import NOT_SET_UP, Json, handle, problem
from notion_station.notion import Board
from notion_station.service import notion_client, setting
from notion_station.state import Store
from task_board.api import create_app

PORT = 8010
NOTION_TIMEOUT_SECONDS = 15  # Someone is waiting
SETTINGS_FOLDER = Path("/etc/notion")

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False)
    database_id: str
    view_id: str


def read_settings(folder: Path) -> Settings | None:
    names = ("NOTION_TOKEN", "NOTION_DATABASE_ID", "NOTION_VIEW_ID")
    try:
        token, database_id, view_id = (
            (folder / name).read_text().strip() for name in names
        )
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


def answerer(settings_folder: Path, state_folder: Path) -> Callable[[object], Json]:
    is_on = Store(state_folder).is_switched_on

    def answer(request: object) -> Json:
        # Each time, so that new settings work without a restart
        settings = read_settings(settings_folder)
        if settings is None:
            return problem("unavailable", NOT_SET_UP)
        now = datetime.now(UTC)
        return handle(request, board_for(settings), is_on, now, "OpenHands")

    return answer


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    answer = answerer(SETTINGS_FOLDER, Path(setting("STATE_DIRECTORY")))
    app = create_app(answer, origin=f"https://{setting('UI_HOST')}")
    # Only pods can reach it, and the network policy only lets the login in
    uvicorn.run(app, host="0.0.0.0", port=PORT, access_log=False, server_header=False)


if __name__ == "__main__":
    main()
