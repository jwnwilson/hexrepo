"""Adds our App to OpenHands and turns it on. Safe to run again.

OpenHands copies the App when it is installed, so every deploy does this.
"""

import logging
import os
import sys
import time
from collections.abc import Callable

import httpx

from harness.agent_profile import BASE_URL, TIMEOUT_SECONDS

NAME = "chat-extras"
APP_DIR = f"/opt/harness/apps/{NAME}"
EXTENSIONS = "/api/canvas-extensions"
# Long, as a new server downloads OpenHands when it first starts
WAIT_SECONDS = 300
PAUSE_SECONDS = 2
# OpenHands answers on its port before the server behind it has started
STARTING = {502, 503, 504}

logger = logging.getLogger(__name__)


def install(client: httpx.Client) -> None:
    body = {"source": APP_DIR, "force": True}
    client.post(f"{EXTENSIONS}/install", json=body).raise_for_status()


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


def turn_on(client: httpx.Client) -> None:
    # A new install is always off
    path = f"{EXTENSIONS}/installed/{NAME}"
    client.patch(path, json={"enabled": True}).raise_for_status()


def main(client: httpx.Client | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger.setLevel(logging.INFO)
    with client or httpx.Client(base_url=BASE_URL, timeout=TIMEOUT_SECONDS) as http:
        http.headers["X-Session-API-Key"] = os.environ.get("LOCAL_BACKEND_API_KEY", "")
        try:
            when_ready(lambda: install(http))
            turn_on(http)
        except httpx.HTTPStatusError as error:
            logger.error("OpenHands answered %s", error.response.status_code)
            return 1
        except httpx.HTTPError as error:
            logger.error("OpenHands is unreachable: %s", type(error).__name__)
            return 1
    logger.info("OpenHands now has the App %s", NAME)
    return 0


if __name__ == "__main__":
    sys.exit(main())
