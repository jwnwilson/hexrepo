"""Makes Claude Code the agent OpenHands uses. Safe to run again.

OpenHands keeps this choice in a profile on the server, not in a file we deploy.
"""

import logging
import os
import sys

import httpx

BASE_URL = "http://127.0.0.1:8000"
PROFILES = "/api/agent-profiles"
NAME = "claude-code"
PROFILE = {"name": NAME, "agent_kind": "acp", "acp_server": "claude-code"}
TIMEOUT_SECONDS = 30

logger = logging.getLogger(__name__)


def find_profile_id(client: httpx.Client) -> str | None:
    profiles = client.get(PROFILES).raise_for_status().json()["profiles"]
    return next((str(p["id"]) for p in profiles if p["name"] == NAME), None)


def activate(client: httpx.Client) -> None:
    profile_id = find_profile_id(client)
    if profile_id is None:
        client.post(f"{PROFILES}/{NAME}", json=PROFILE).raise_for_status()
        profile_id = find_profile_id(client)
    if profile_id is None:
        raise ValueError("the new profile is missing")
    client.post(f"{PROFILES}/{profile_id}/activate").raise_for_status()


def main(client: httpx.Client | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger.setLevel(logging.INFO)
    with client or httpx.Client(base_url=BASE_URL, timeout=TIMEOUT_SECONDS) as http:
        http.headers["X-Session-API-Key"] = os.environ.get("LOCAL_BACKEND_API_KEY", "")
        try:
            activate(http)
        except httpx.HTTPStatusError as error:
            logger.error("OpenHands answered %s", error.response.status_code)
            return 1
        except httpx.HTTPError as error:
            logger.error("OpenHands is unreachable: %s", type(error).__name__)
            return 1
        except (KeyError, TypeError, ValueError):
            logger.error("OpenHands sent an unexpected response")
            return 1
    logger.info("OpenHands now uses Claude Code for new conversations")
    return 0


if __name__ == "__main__":
    sys.exit(main())
