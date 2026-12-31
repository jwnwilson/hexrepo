"""Looks for approvals every 30 seconds.

Runs in a pod of its own, because it holds a key that can approve pull requests, which
no agent may get.
"""

import logging
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import jwt

from approver.watch import Look, Watcher
from harness.github_token import (
    TokenError,
    build_app_jwt,
    fetch_installation_token,
    write_token,
)
from notion_station import github
from notion_station.calls import ServiceError
from notion_station.github import PullRequests
from notion_station.notion import Board
from notion_station.service import notion_client

SETTINGS = Path("/etc")  # With a folder for each secret
TOKEN_PATH = Path("/run/approver/token")
PAUSE_SECONDS = 30
TIMEOUT_SECONDS = 30
RENEW_BEFORE = timedelta(minutes=10)
# The App also has write access to code, or GitHub wouldn't count its approvals. A
# token doesn't need that
PERMISSIONS = {"pull_requests": "write"}

logger = logging.getLogger("approver")


@dataclass(frozen=True)
class NotionSettings:
    token: str = field(repr=False)
    database_id: str
    view_id: str


@dataclass(frozen=True)
class AppSettings:
    app_id: str
    installation_id: str
    owner: str
    repository: str
    key: str = field(repr=False)


def _read(settings: Path, *names: str) -> tuple[str, ...] | None:
    """Each time, so that new settings work without a restart. None without them."""
    try:
        return tuple((settings / name).read_text().strip() for name in names)
    except FileNotFoundError:
        return None


def notion_settings(settings: Path) -> NotionSettings | None:
    names = ("NOTION_TOKEN", "NOTION_DATABASE_ID", "NOTION_VIEW_ID")
    found = _read(settings, *(f"notion/{name}" for name in names))
    return NotionSettings(*found) if found else None


def app_settings(settings: Path) -> AppSettings | None:
    found = _read(
        settings,
        "approver/APPROVER_APP_ID",
        "approver/APPROVER_INSTALLATION_ID",
        "approver/APPROVER_OWNER",
        "approver/TASK_REPOSITORY",
        "approver-key/approver-app.pem",
    )
    return AppSettings(*found) if found else None


class Token:
    """A one-hour token in a file, because that is where PullRequests reads it."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._made_for: AppSettings | None = None
        self._expires_at = datetime.min.replace(tzinfo=UTC)

    def renew(self, app: AppSettings, client: httpx.Client, now: datetime) -> None:
        if app == self._made_for and now < self._expires_at - RENEW_BEFORE:
            return
        try:
            app_jwt = build_app_jwt(app.app_id, app.key, now)
            token = fetch_installation_token(
                app_jwt, app.installation_id, [app.repository], client, PERMISSIONS
            )
            write_token(token, self.path)
        except (TokenError, OSError) as error:
            raise ServiceError(f"No GitHub token. {error}") from None
        except (ValueError, jwt.PyJWTError) as error:
            name = type(error).__name__
            raise ServiceError(f"Cannot use the approver's key: {name}") from None
        self._made_for, self._expires_at = app, token.expires_at


@contextmanager
def _watcher(
    notion: NotionSettings, app: AppSettings | None, token: Token
) -> Iterator[Watcher]:
    with (
        notion_client(notion.token, TIMEOUT_SECONDS) as pages,
        httpx.Client(base_url=github.API_URL, timeout=TIMEOUT_SECONDS) as pulls,
    ):

        def connect() -> PullRequests | None:
            if app is None:
                return None
            token.renew(app, pulls, datetime.now(UTC))
            return PullRequests(pulls, app.repository, token.path)

        board = Board(pages, notion.database_id, notion.view_id)
        yield Watcher(board, connect, app.owner if app else "")


def run_once(
    looks: Mapping[str, Look], token: Token, settings: Path = SETTINGS
) -> Mapping[str, Look]:
    """Returns what to compare with next time, which is the same after a failure."""
    try:
        notion = notion_settings(settings)
        if notion is None:
            return looks
        with _watcher(notion, app_settings(settings), token) as watcher:
            return watcher.run_pass(looks)
    except (ServiceError, OSError) as error:
        logger.warning("Will try again. %s", error)
        return looks


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger.setLevel(logging.INFO)
    logger.info("Looking for approvals")
    token = Token(TOKEN_PATH)
    looks: Mapping[str, Look] = {}
    while True:
        looks = run_once(looks, token)
        time.sleep(PAUSE_SECONDS)


if __name__ == "__main__":
    main()
