"""Checks a settings file and splits it into the files each service needs."""

import argparse
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from dotenv import dotenv_values

APP_KEY_FILE = "github-app.pem"
DEFAULT_ENV_FILE = ".env.host"
REQUIRED = (
    "UI_HOST",
    "AUTH0_DOMAIN",
    "OAUTH2_PROXY_CLIENT_ID",
    "OAUTH2_PROXY_CLIENT_SECRET",
    "OAUTH2_PROXY_COOKIE_SECRET",
    "ALLOWED_EMAIL",
    "ACME_EMAIL",
    "LOCAL_BACKEND_API_KEY",
    "GITHUB_APP_ID",
    "GITHUB_APP_INSTALLATION_ID",
    "GITHUB_REPOSITORIES",
)
# Optional, but only as a set
NOTION = ("NOTION_TOKEN", "NOTION_DATABASE_ID")
# systemd and Docker Compose each treat these differently in env files
UNSAFE_CHARACTERS = re.compile(r"[\s'\"\\$#]")
# Whole addresses only, so a typo can't let in a whole domain
EMAIL_ADDRESS = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
PRIVATE_FILE = 0o600
PRIVATE_DIR = 0o700


class SettingsError(Exception):
    """A setting is missing or unusable. Never contains the value."""


def find_missing(required: Sequence[str], env: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(name for name in required if not env.get(name, "").strip())


def find_unsafe(names: Sequence[str], env: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(name for name in names if UNSAFE_CHARACTERS.search(env.get(name, "")))


def required_names(env: Mapping[str, str]) -> tuple[str, ...]:
    has_notion = len(find_missing(NOTION, env)) < len(NOTION)
    return (*REQUIRED, *NOTION) if has_notion else REQUIRED


def _notion_files(env: Mapping[str, str]) -> dict[str, str]:
    if find_missing(NOTION, env):
        return {}
    repository = env["GITHUB_REPOSITORIES"].split(",")[0].strip()
    pairs = [
        *((name, env[name]) for name in NOTION),
        ("TASK_REPOSITORY", repository),
        ("UI_HOST", env["UI_HOST"]),
    ]
    return {"notion.env": _env_file(pairs)}


def split_emails(value: str) -> tuple[str, ...]:
    return tuple(value.split(","))


def _env_file(pairs: Iterable[tuple[str, str]]) -> str:
    return "".join(f"{name}={value}\n" for name, value in pairs)


def render_files(env: Mapping[str, str]) -> dict[str, str]:
    """Each service gets only what it needs. The agent can read its own service's."""
    ui_host = env["UI_HOST"]
    return {
        "edge.env": _env_file(
            [
                ("UI_HOST", ui_host),
                ("ACME_EMAIL", env["ACME_EMAIL"]),
                # Auth0's issuer ends in a slash, and it has to match exactly
                (
                    "OAUTH2_PROXY_OIDC_ISSUER_URL",
                    f"https://{env['AUTH0_DOMAIN']}/",
                ),
                (
                    "OAUTH2_PROXY_REDIRECT_URL",
                    f"https://{ui_host}/oauth2/callback",
                ),
                ("OAUTH2_PROXY_CLIENT_ID", env["OAUTH2_PROXY_CLIENT_ID"]),
                ("OAUTH2_PROXY_CLIENT_SECRET", env["OAUTH2_PROXY_CLIENT_SECRET"]),
                ("OAUTH2_PROXY_COOKIE_SECRET", env["OAUTH2_PROXY_COOKIE_SECRET"]),
            ]
        ),
        "canvas.env": _env_file(
            [
                ("LOCAL_BACKEND_API_KEY", env["LOCAL_BACKEND_API_KEY"]),
                # OpenHands answers 403 to any public name that isn't listed
                ("OH_ALLOWED_HOSTS", ui_host),
            ]
        ),
        "github.env": _env_file(
            (name, env[name])
            for name in (
                "GITHUB_APP_ID",
                "GITHUB_APP_INSTALLATION_ID",
                "GITHUB_REPOSITORIES",
            )
        ),
        "allowed-emails.txt": "".join(
            f"{email}\n" for email in split_emails(env["ALLOWED_EMAIL"])
        ),
        **_notion_files(env),
    }


def check(
    env: Mapping[str, str], app_key: Path, env_file: str = DEFAULT_ENV_FILE
) -> None:
    required = required_names(env)
    if missing := find_missing(required, env):
        raise SettingsError(f"Missing in {env_file}: {', '.join(missing)}")
    if unsafe := find_unsafe(required, env):
        raise SettingsError(
            f"Remove spaces, quotes, $, # or \\ in: {', '.join(unsafe)}"
        )
    if not all(map(EMAIL_ADDRESS.fullmatch, split_emails(env["ALLOWED_EMAIL"]))):
        raise SettingsError(
            f"ALLOWED_EMAIL in {env_file} must be full email addresses, "
            "separated by commas without spaces"
        )
    if not app_key.is_file():
        raise SettingsError(f"Missing the GitHub App's private key: {APP_KEY_FILE}")


def write_staging(
    env: Mapping[str, str],
    app_key: Path,
    out_dir: Path,
    env_file: str = DEFAULT_ENV_FILE,
) -> None:
    check(env, app_key, env_file)
    out_dir.mkdir(mode=PRIVATE_DIR, parents=True, exist_ok=True)
    for name, content in {
        **render_files(env),
        APP_KEY_FILE: app_key.read_text(),
    }.items():
        path = out_dir / name
        path.touch(mode=PRIVATE_FILE)
        path.write_text(content)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("out_dir", type=Path, nargs="?", help="leave out to only check")
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE)
    args = parser.parse_args(argv)
    values = dotenv_values(args.project_dir / args.env_file, interpolate=False)
    env = {name: value or "" for name, value in values.items()}
    app_key = args.project_dir / APP_KEY_FILE
    try:
        if args.out_dir is None:
            check(env, app_key, args.env_file)
        else:
            write_staging(env, app_key, args.out_dir, args.env_file)
    except SettingsError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
