"""Adds our App to OpenHands and turns it on. Safe to run again.

OpenHands copies the App when it is installed, so every deploy does this.
"""

import logging
import os
import sys
import time

import httpx

from harness.agent_profile import BASE_URL, TIMEOUT_SECONDS

NAME = "chat-extras"
APP_DIR = f"/opt/harness/apps/{NAME}"
EXTENSIONS = "/api/canvas-extensions"
# 5 minutes, as a new server downloads OpenHands when it first starts
ATTEMPTS = 150
PAUSE_SECONDS = 2
# OpenHands answers on its port before the server behind it has started
STARTING = {502, 503, 504}

logger = logging.getLogger(__name__)


def install(client: httpx.Client) -> None:
    body = {"source": APP_DIR, "force": True}
    client.post(f"{EXTENSIONS}/install", json=body).raise_for_status()


def install_when_ready(client: httpx.Client) -> None:
    for _ in range(ATTEMPTS - 1):
        try:
            return install(client)
        except httpx.ConnectError:
            pass
        except httpx.HTTPStatusError as error:
            if error.response.status_code not in STARTING:
                raise
        time.sleep(PAUSE_SECONDS)
    install(client)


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
            install_when_ready(http)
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
