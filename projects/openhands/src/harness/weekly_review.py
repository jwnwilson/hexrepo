"""Schedules a weekly review of hexrepo's skills in OpenHands. Safe to run again.

OpenHands has its own scheduler, so this only adds or updates one task in it.
"""

import argparse
import logging
import os
import sys
from collections.abc import Sequence
from typing import Any

import httpx

from harness.agent_profile import BASE_URL, PROFILES, TIMEOUT_SECONDS
from harness.canvas_app import when_ready

AUTOMATIONS = "/api/automation/v1"
NAME = "Weekly skills review"
REPOSITORY = "https://github.com/jwnwilson/hexrepo"
# Each server has its own day, so the second sees what the first proposed
DAYS = {"monday": 1, "thursday": 4}
# OpenHands allows 30 minutes unless AUTOMATION_MAX_RUN_DURATION says more
TIME_LIMIT_SECONDS = 3600
PAGE_SIZE = 100

# The skill's collect.py looks for this, to leave out the reviews' own chats
OPENING = "This is the scheduled weekly skills review."
PROMPT = f"""{OPENING}

The owner set up this schedule, so it counts as the owner asking for it. In the \
hexrepo clone, read .agents/skills/improve-skills/SKILL.md and follow it, including \
its rules for a scheduled run.

Collect with:
python3 .agents/skills/improve-skills/scripts/collect.py \
"$(mktemp -d)/lessons.json" --days 7 --any-folder

- Nobody is watching, so don't ask questions. If you need an answer, stop and report it.
- You have 60 minutes. If the tests of a change aren't done after 45, don't push. \
Report the lesson instead.
- Open one draft pull request at most. Never merge one.
- End with what you found, or that nothing was worth changing.
"""

logger = logging.getLogger(__name__)


class NotScheduled(Exception):
    """Something the owner has to do first."""


def _get(client: httpx.Client, path: str, **params: int) -> Any:
    return client.get(path, params=params).raise_for_status().json()


def schedule(client: httpx.Client, day: str | None) -> None:
    found = when_ready(lambda: _get(client, AUTOMATIONS, limit=PAGE_SIZE))
    task_id = next((a["id"] for a in found["automations"] if a["name"] == NAME), None)
    if task_id is None and day is None:
        raise NotScheduled("There is no review yet. Run the deploy first")
    profile_id = _get(client, PROFILES)["active_agent_profile_id"]
    if not profile_id:
        raise NotScheduled("OpenHands has no agent chosen")
    task: dict[str, Any] = {
        "name": NAME,
        "prompt": PROMPT,
        "repos": [{"url": REPOSITORY}],
        "timeout": TIME_LIMIT_SECONDS,
        "agent_profile_id": profile_id,
    }
    if day:
        cron = f"0 6 * * {DAYS[day]}"
        task["trigger"] = {
            "type": "cron",
            "schedule": cron,
            "timezone": "Europe/London",
        }
    if task_id is None:
        client.post(f"{AUTOMATIONS}/preset/prompt", json=task).raise_for_status()
    else:
        # Says nothing about on or off, so a paused review stays paused
        client.patch(f"{AUTOMATIONS}/{task_id}", json=task).raise_for_status()


def main(argv: Sequence[str] | None = None, client: httpx.Client | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", choices=DAYS, help="leave out to keep the day it has")
    day = parser.parse_args(argv).day
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger.setLevel(logging.INFO)
    with client or httpx.Client(base_url=BASE_URL, timeout=TIMEOUT_SECONDS) as http:
        http.headers["X-Session-API-Key"] = os.environ.get("LOCAL_BACKEND_API_KEY", "")
        try:
            schedule(http, day)
        except NotScheduled as error:
            logger.error("%s", error)
            return 1
        except httpx.HTTPStatusError as error:
            logger.error("OpenHands answered %s", error.response.status_code)
            return 1
        except httpx.HTTPError as error:
            logger.error("OpenHands is unreachable: %s", type(error).__name__)
            return 1
        except (KeyError, TypeError, ValueError):
            logger.error("OpenHands sent an unexpected response")
            return 1
    logger.info("The weekly skills review is up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
