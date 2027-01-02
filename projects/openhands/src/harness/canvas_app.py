"""Adds our Apps to OpenHands and turns them on. Safe to run again.

OpenHands copies an App when it is installed, so every deploy does this. It reads the
new one before it deletes the old, so one that it refuses leaves the old one in place.
Except while the backend of any App runs: then the old one goes first, and if the new one
is refused, there is none until this runs again.
"""

import logging
import os
import sys
import time
from collections.abc import Callable, Sequence

import httpx

from harness.agent_profile import BASE_URL, TIMEOUT_SECONDS

DEFAULT_APPS = ("chat-extras",)
APPS_DIR = "/opt/harness/apps"
EXTENSIONS = "/api/canvas-extensions"
# Long, as a new server downloads OpenHands when it first starts
WAIT_SECONDS = 300
PAUSE_SECONDS = 2
# OpenHands answers on its port before the server behind it has started
STARTING = {502, 503, 504}

logger = logging.getLogger(__name__)


def install(client: httpx.Client, name: str) -> None:
    folder = os.environ.get("APPS_DIR") or APPS_DIR
    body = {"source": f"{folder}/{name}", "force": True}
    answer = client.post(f"{EXTENSIONS}/install", json=body)
    if answer.status_code == httpx.codes.CONFLICT:
        # It replaces no App while the backend of any App runs. Ours have none, so
        # nothing is lost if it is removed first
        remove(client, name)
        answer = client.post(f"{EXTENSIONS}/install", json={**body, "force": False})
    answer.raise_for_status()


def remove(client: httpx.Client, name: str) -> None:
    answer = client.delete(f"{EXTENSIONS}/installed/{name}")
    if answer.status_code != httpx.codes.NOT_FOUND:
        answer.raise_for_status()


def is_starting(error: httpx.HTTPError) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in STARTING
    return isinstance(error, httpx.TransportError)


def when_ready[T](action: Callable[[], T]) -> T:
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        try:
            return action()
        except httpx.HTTPError as error:
            if not is_starting(error) or time.monotonic() >= deadline:
                raise
        time.sleep(PAUSE_SECONDS)


def turn_on(client: httpx.Client, name: str) -> None:
    # A new install is always off
    path = f"{EXTENSIONS}/installed/{name}"
    client.patch(path, json={"enabled": True}).raise_for_status()


def add(client: httpx.Client, name: str) -> None:
    when_ready(lambda: install(client, name))
    turn_on(client, name)
    logger.info("OpenHands now has the App %s", name)


def add_all(client: httpx.Client, names: Sequence[str]) -> bool:
    """A broken App doesn't stop the next one. A server that is down does."""
    is_ok = True
    for name in names:
        try:
            add(client, name)
        except httpx.HTTPStatusError as error:
            logger.error(
                "OpenHands answered %s to %s", error.response.status_code, name
            )
            if is_starting(error):
                return False
            is_ok = False
        except httpx.HTTPError as error:
            logger.error("OpenHands is unreachable: %s", type(error).__name__)
            return False
    return is_ok


def main(names: Sequence[str] = (), client: httpx.Client | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger.setLevel(logging.INFO)
    with client or httpx.Client(base_url=BASE_URL, timeout=TIMEOUT_SECONDS) as http:
        http.headers["X-Session-API-Key"] = os.environ.get("LOCAL_BACKEND_API_KEY", "")
        return 0 if add_all(http, names or DEFAULT_APPS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
