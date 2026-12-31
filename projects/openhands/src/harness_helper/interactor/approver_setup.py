"""Saves the settings of the GitHub App that records approvals.

Checks the App and its key, and finds where it is installed and who the owner is
in Notion.
"""

import argparse
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import jwt
from dotenv import dotenv_values

from harness.github_token import API_URL, TIMEOUT_SECONDS, TokenError, build_app_jwt
from harness.settings import APPROVER, APPROVER_KEY_FILE
from harness_helper.adaptor.files import write_whole
from harness_helper.adaptor.github import APPROVER_SLUG
from harness_helper.domain.errors import StateError
from harness_helper.interactor.connections import notion_client

ENV_FILE = ".env.k3s"
# GitHub only counts approvals from an App that can write code
NEEDED = {"contents": "write", "pull_requests": "write"}
PEOPLE_AT_ONCE = 100


class SetupError(Exception):
    """What to do about it. Never contains a secret."""


@dataclass(frozen=True)
class Choices:
    key_file: Path
    app_id: str
    owner: str = ""


def _get(client: httpx.Client, url: str, **options: Any) -> Any:
    try:
        response = client.get(url, **options)
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as error:
        raise SetupError(
            f"{httpx.URL(url).path} answered {error.response.status_code}"
        ) from None
    except (httpx.HTTPError, ValueError) as error:
        raise SetupError(f"No usable answer: {type(error).__name__}") from None


def _sign_in(client: httpx.Client, app_id: str, key: str) -> dict[str, str]:
    """GitHub hides a private App from everyone else, so it can't be found by name."""
    if not (app_id.isascii() and app_id.isdigit()):
        raise SetupError("Add APP_ID=, the number under About on the App's page")
    try:
        app_jwt = build_app_jwt(app_id, key, datetime.now(UTC))
    except (ValueError, jwt.PyJWTError) as error:
        raise SetupError(f"This is not a usable key: {type(error).__name__}") from None
    headers = {"Authorization": f"Bearer {app_jwt}"}
    try:
        slug = _get(client, f"{API_URL}/app", headers=headers)["slug"]
    except SetupError as error:
        raise SetupError(
            f"GitHub doesn't accept this key for App {app_id}: {error}"
        ) from None
    if slug != APPROVER_SLUG:
        raise SetupError(f"App {app_id} is {slug}, not {APPROVER_SLUG}")
    return headers


def find_installation(
    client: httpx.Client, headers: Mapping[str, str], repository: str
) -> str:
    installed = _get(client, f"{API_URL}/app/installations", headers=headers)
    if len(installed) != 1:
        raise SetupError(f"Install {APPROVER_SLUG} once, on {repository} only")
    (found,) = installed
    if found["repository_selection"] != "selected":
        raise SetupError(
            f"{APPROVER_SLUG} can reach every repository. Choose only {repository}"
        )
    missing = [
        name
        for name, access in NEEDED.items()
        if found["permissions"].get(name) != access
    ]
    if missing:
        raise SetupError(
            f"{APPROVER_SLUG} needs read and write access to: {', '.join(missing)}"
        )
    return str(found["id"])


def find_owner(client: httpx.Client, name: str) -> tuple[str, str]:
    """The owner's ID and name in Notion. `name` is only needed to choose."""
    try:
        found = _get(client, "/v1/users", params={"page_size": PEOPLE_AT_ONCE})
    except SetupError as error:
        raise SetupError(
            f"{error}. In Notion, allow the connection to read user information"
        ) from None
    if found.get("has_more"):
        raise SetupError("There are too many people in this Notion workspace")
    people = [user for user in found["results"] if user.get("type") == "person"]
    chosen = [user for user in people if not name or user.get("name") == name]
    if len(chosen) != 1:
        names = ", ".join(str(user.get("name")) for user in people) or "nobody"
        raise SetupError(f"Notion shows {names}. Choose one with OWNER='their name'")
    return str(chosen[0]["id"]), str(chosen[0].get("name"))


def save(project_dir: Path, values: Mapping[str, str], key: str) -> None:
    path = project_dir / ENV_FILE
    kept = [
        line
        for line in path.read_text().splitlines()
        if line.split("=", 1)[0] not in values
    ]
    added = [f"{name}={value}" for name, value in values.items()]
    write_whole(project_dir / APPROVER_KEY_FILE, key)
    write_whole(path, "\n".join([*kept, *added]) + "\n")


def set_up(
    project_dir: Path,
    chosen: Choices,
    github: httpx.Client,
    connect_notion: Callable[[str], httpx.Client] = notion_client,
) -> str:
    """Returns the owner's name in Notion. Saves nothing unless everything fits."""
    env = dotenv_values(project_dir / ENV_FILE, interpolate=False)
    token, repositories = env.get("NOTION_TOKEN"), env.get("GITHUB_REPOSITORIES")
    if not token or not repositories:
        raise SetupError(f"Set up Notion in {ENV_FILE} first")
    try:
        key = chosen.key_file.expanduser().read_text()
    except (OSError, ValueError) as error:
        raise SetupError(f"Cannot read the key: {type(error).__name__}") from None
    headers = _sign_in(github, chosen.app_id, key)
    repository = repositories.split(",")[0].strip()
    installation_id = find_installation(github, headers, repository)
    with connect_notion(token) as notion:
        owner, owner_name = find_owner(notion, chosen.owner)
    save(
        project_dir,
        dict(zip(APPROVER, (chosen.app_id, installation_id, owner), strict=True)),
        key,
    )
    return owner_name


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("key_file", type=Path)
    parser.add_argument("--app-id", default="")
    parser.add_argument("--owner", default="")
    args = parser.parse_args(argv)
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS) as github:
            chosen = Choices(args.key_file, args.app_id, args.owner)
            owner = set_up(args.project_dir, chosen, github)
    except (SetupError, TokenError, StateError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Saved. Only {owner} can approve with a comment in Notion.")
    print(f"Delete {args.key_file}: it is now in {APPROVER_KEY_FILE}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
