"""Prints who owns the repositories the GitHub App can reach, and the App's ID."""

import argparse
import re
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import httpx
import jwt
from dotenv import dotenv_values

from harness.github_token import API_URL, TIMEOUT_SECONDS, TokenError, build_app_jwt
from harness.settings import APP_KEY_FILE

LOGIN = re.compile(r"[A-Za-z0-9_-]+")


def fetch_owner(project_dir: Path, client: httpx.Client) -> tuple[str, int]:
    env = dotenv_values(project_dir / ".env.host", interpolate=False)
    app_id = env.get("GITHUB_APP_ID") or ""
    installation_id = env.get("GITHUB_APP_INSTALLATION_ID") or ""
    try:
        private_key = (project_dir / APP_KEY_FILE).read_text()
        app_jwt = build_app_jwt(app_id, private_key, datetime.now(UTC))
    except (OSError, ValueError, jwt.PyJWTError) as error:
        raise TokenError(f"Cannot use the app key: {type(error).__name__}") from None
    try:
        response = client.get(
            f"{API_URL}/app/installations/{installation_id}",
            headers={"Authorization": f"Bearer {app_jwt}"},
        ).raise_for_status()
        body = response.json()
        login, reported_id = str(body["account"]["login"]), int(body["app_id"])
    except httpx.HTTPStatusError as error:
        raise TokenError(f"GitHub answered {error.response.status_code}") from None
    except httpx.HTTPError as error:
        raise TokenError(f"GitHub is unreachable: {type(error).__name__}") from None
    except (KeyError, TypeError, ValueError):
        raise TokenError("GitHub sent an unexpected response") from None
    if not LOGIN.fullmatch(login):
        raise TokenError("GitHub sent an unexpected owner")
    return login, reported_id


def main(argv: Sequence[str] | None = None, client: httpx.Client | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", type=Path)
    args = parser.parse_args(argv)
    with client or httpx.Client(timeout=TIMEOUT_SECONDS) as http:
        try:
            login, app_id = fetch_owner(args.project_dir, http)
        except TokenError as error:
            print(error, file=sys.stderr)
            return 1
    print(login, app_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
