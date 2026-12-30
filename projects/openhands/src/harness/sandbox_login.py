"""Writes the settings for the sandboxes' login, from those of the OpenHands login."""

import base64
import hashlib
import hmac
import sys
from collections.abc import Mapping
from pathlib import Path

from dotenv import dotenv_values

from harness.settings import PRIVATE_FILE

SHARED = (
    "OAUTH2_PROXY_OIDC_ISSUER_URL",
    "OAUTH2_PROXY_CLIENT_ID",
    "OAUTH2_PROXY_CLIENT_SECRET",
)
COOKIE_SECRET = "OAUTH2_PROXY_COOKIE_SECRET"


def sandbox_settings(edge: Mapping[str, str]) -> dict[str, str]:
    """The agent's app sees the sandbox's cookie, so its secret must not open
    OpenHands. It can't be turned back into the original one."""
    key = edge[COOKIE_SECRET].encode()
    derived = hmac.digest(key, b"sandbox-login", hashlib.sha256)
    return {
        **{name: edge[name] for name in SHARED},
        COOKIE_SECRET: base64.urlsafe_b64encode(derived).decode(),
    }


def main(source: Path, target: Path) -> None:
    values = dotenv_values(source, interpolate=False)
    settings = sandbox_settings({name: value or "" for name, value in values.items()})
    target.touch(mode=PRIVATE_FILE)
    target.write_text("".join(f"{name}={value}\n" for name, value in settings.items()))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
