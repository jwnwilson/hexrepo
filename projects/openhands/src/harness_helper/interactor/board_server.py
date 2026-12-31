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

from harness_helper.adaptor.approval_desk import desk_at
from harness_helper.adaptor.files import FileStore, ViewChoice
from harness_helper.adaptor.notion import NotionBoard
from harness_helper.domain.errors import StateError
from harness_helper.domain.interfaces import Desk
from harness_helper.domain.models import OPENHANDS
from harness_helper.domain.task_board import (
    NOT_SET_UP,
    VIEW_UNKNOWN,
    Json,
    handle,
    problem,
)
from harness_helper.interactor.board_api import create_app
from harness_helper.interactor.connections import notion_client, setting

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
def board_for(settings: Settings) -> NotionBoard:
    """Kept, because a new one asks Notion for its own IDs first."""
    return NotionBoard(
        notion_client(settings.token, NOTION_TIMEOUT_SECONDS),
        settings.database_id,
        settings.view_id,
        OPENHANDS,
    )


def answerer(
    settings_folder: Path,
    state_folder: Path,
    view_folder: Path,
    desk: Desk | None = None,
) -> Callable[[object, str], Json]:
    progress = FileStore(state_folder)

    def answer(request: object, email: str) -> Json:
        # Each time, so that a new secret on the cluster works without a restart
        settings = read_settings(settings_folder)
        if settings is None:
            return problem("unavailable", NOT_SET_UP)
        choice = ViewChoice(view_folder, settings.view_id)
        try:
            chosen = replace(settings, view_id=choice.view_id_for(request))
        except StateError as error:
            logger.error("%s", error)
            return problem("unavailable", VIEW_UNKNOWN)
        now, board = datetime.now(UTC), board_for(chosen)
        return handle(
            request, board, progress, now, OPENHANDS, choice.save, email, desk
        )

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
    # Only on the cluster
    url = os.environ.get("APPROVALS_URL")
    desk = desk_at(url) if url else None
    answer = answerer(SETTINGS_FOLDER, Path(state), Path(view), desk)
    app = create_app(answer, origin=f"https://{setting('UI_HOST')}")
    uvicorn.run(app, **listener(os.environ), access_log=False, server_header=False)


if __name__ == "__main__":
    main()
