"""Two tokens from the GitHub App's key, which the agent never sees.

The agent gets one that only reads, in a file. The other can write: it is made
for one request, and is never saved, logged or given to the agent.
"""

import logging
import os
import re
from collections.abc import Mapping
from datetime import UTC, datetime

import httpx
import jwt

from harness.github_token import (
    KEY_PATH,
    TOKEN_PATH,
    InstallationToken,
    TokenError,
    build_app_jwt,
    fetch_installation_token,
    parse_repositories,
    write_token,
)

READ = {
    "contents": "read",
    "pull_requests": "read",
    "checks": "read",
    "actions": "read",
    "statuses": "read",
}
# Never "workflows", which could reach the repository's secrets
WRITE = {"contents": "write", "pull_requests": "write"}
REFRESH_SECONDS = 1800  # A token lasts an hour
RETRY_SECONDS = 60
FULL_NAME = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")

logger = logging.getLogger(__name__)


def _setting(name: str) -> str:
    try:
        return os.environ[name]
    except KeyError:
        raise TokenError(f"{name} is not set") from None


def repository() -> str:
    """The only one that anything here can reach, as owner/name."""
    full_name = _setting("GITHUB_REPOSITORY")
    if not FULL_NAME.fullmatch(full_name):
        raise TokenError("GITHUB_REPOSITORY must be owner/name")
    return full_name


def _fetch(client: httpx.Client, permissions: Mapping[str, str]) -> InstallationToken:
    repositories = parse_repositories(repository().split("/")[1])
    app_id = _setting("GITHUB_APP_ID")
    installation_id = _setting("GITHUB_APP_INSTALLATION_ID")
    try:
        app_jwt = build_app_jwt(app_id, KEY_PATH.read_text(), datetime.now(UTC))
    except (OSError, ValueError, jwt.PyJWTError) as error:
        raise TokenError(f"Cannot use the app key: {type(error).__name__}") from None
    return fetch_installation_token(
        app_jwt, installation_id, repositories, client, permissions
    )


def refresh_read_token(client: httpx.Client) -> int:
    """Save a new token for the agent. Returns the seconds until the next one."""
    try:
        write_token(_fetch(client, READ), TOKEN_PATH)
    except TokenError as error:
        logger.error("Kept the previous token. %s", error)
        return RETRY_SECONDS
    except OSError as error:
        logger.error("Couldn't save the agent's token: %s", type(error).__name__)
        return RETRY_SECONDS
    return REFRESH_SECONDS


def write_token_for(client: httpx.Client) -> str:
    """A new one each time. Nothing here keeps it."""
    return _fetch(client, WRITE).value
