"""Swaps the GitHub App's key for a one-hour token the agent can use.

Runs as root on the server, so the agent never sees the key itself.
"""

import logging
import os
import re
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import jwt

API_URL = "https://api.github.com"
KEY_PATH = Path("/etc/harness/github-app.pem")
TOKEN_PATH = Path("/run/harness/github-token")
TOKEN_MODE = 0o640
CLOCK_DRIFT = timedelta(seconds=60)
JWT_LIFETIME = timedelta(minutes=9)  # GitHub refuses more than 10
TIMEOUT_SECONDS = 15
REFUSALS = (401, 403, 404, 422)  # A wrong key, or the App was removed
REPOSITORY_NAME = re.compile(r"[A-Za-z0-9._-]+")

logger = logging.getLogger(__name__)


class TokenError(Exception):
    """No token was issued. Never contains the key, the JWT or a response body."""


class TokenRefused(TokenError):
    """GitHub won't issue one, however often it is asked."""


@dataclass(frozen=True)
class InstallationToken:
    value: str = field(repr=False)
    expires_at: datetime


def build_app_jwt(app_id: str, private_key: str, now: datetime) -> str:
    claims = {
        "iss": app_id,
        "iat": int((now - CLOCK_DRIFT).timestamp()),
        "exp": int((now + JWT_LIFETIME).timestamp()),
    }
    return jwt.encode(claims, private_key, algorithm="RS256")


def parse_repositories(value: str) -> tuple[str, ...]:
    """GitHub grants every repository when the list is missing, so be strict."""
    names = tuple(name.strip() for name in value.split(","))
    if not all(REPOSITORY_NAME.fullmatch(name) for name in names):
        raise TokenError("GITHUB_REPOSITORIES must be names separated by commas")
    return names


def _is_rate_limited(response: httpx.Response) -> bool:
    """GitHub also answers 403 for that, but trying again later helps."""
    headers = response.headers
    return "retry-after" in headers or headers.get("x-ratelimit-remaining") == "0"


def fetch_installation_token(
    app_jwt: str,
    installation_id: str,
    repositories: Sequence[str],
    client: httpx.Client,
    permissions: Mapping[str, str] | None = None,
) -> InstallationToken:
    """With all the App's permissions, unless `permissions` names fewer."""
    limits = {"permissions": dict(permissions)} if permissions else {}
    try:
        response = client.post(
            f"{API_URL}/app/installations/{installation_id}/access_tokens",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {app_jwt}",
            },
            json={"repositories": list(repositories), **limits},
        )
    except httpx.HTTPError as error:
        raise TokenError(f"GitHub is unreachable: {type(error).__name__}") from None
    if response.status_code in REFUSALS and not _is_rate_limited(response):
        raise TokenRefused(f"GitHub answered {response.status_code}")
    if response.status_code != httpx.codes.CREATED:
        raise TokenError(f"GitHub answered {response.status_code}")
    try:
        body = response.json()
        return InstallationToken(
            value=str(body["token"]),
            expires_at=datetime.fromisoformat(body["expires_at"]),
        )
    except (KeyError, TypeError, ValueError):
        raise TokenError("GitHub sent an unexpected response") from None


def write_token(token: InstallationToken, path: Path) -> None:
    """Replace the file in one step, so readers never see half a token."""
    descriptor, name = tempfile.mkstemp(dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w") as file:
            file.write(token.value)
        temporary.chmod(TOKEN_MODE)
        temporary.replace(path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def refresh(client: httpx.Client) -> datetime:
    try:
        app_id = os.environ["GITHUB_APP_ID"]
        installation_id = os.environ["GITHUB_APP_INSTALLATION_ID"]
        repositories = parse_repositories(os.environ["GITHUB_REPOSITORIES"])
    except KeyError as error:
        raise TokenError(f"{error.args[0]} is not set") from None
    try:
        app_jwt = build_app_jwt(app_id, KEY_PATH.read_text(), datetime.now(UTC))
    except (OSError, ValueError, jwt.PyJWTError) as error:
        raise TokenError(f"Cannot use the app key: {type(error).__name__}") from None
    token = fetch_installation_token(app_jwt, installation_id, repositories, client)
    write_token(token, TOKEN_PATH)
    return token.expires_at


def main(client: httpx.Client | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger.setLevel(logging.INFO)
    with client or httpx.Client(timeout=TIMEOUT_SECONDS) as http:
        try:
            expires_at = refresh(http)
        except (TokenError, OSError) as error:
            logger.error("Kept the previous token. %s", error)
            return 1
    logger.info("New token expires at %s", expires_at.isoformat())
    return 0


if __name__ == "__main__":
    sys.exit(main())
