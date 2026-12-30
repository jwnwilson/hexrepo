"""Takes tasks from Notion to a merged pull request, one pass at a time.

A systemd timer runs this every 30 seconds. The agent never sees the Notion token.
"""

import argparse
import logging
import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

import httpx

from harness.agent_profile import BASE_URL as OPENHANDS_URL
from harness.github_token import API_URL as GITHUB_URL
from harness.github_token import TOKEN_PATH
from notion_station.calls import ServiceError
from notion_station.github import PullRequests
from notion_station.notion import API_URL, API_VERSION, Board, Status
from notion_station.openhands import Agent
from notion_station.state import StateError, Store
from notion_station.station import Station

TIMEOUT_SECONDS = 60
WAITING = (Status.BLOCKED, Status.IN_REVIEW)

logger = logging.getLogger("notion_station")


def check(board: Board, agent: Agent, pull_requests: PullRequests) -> bool:
    """Tests every connection and lists what would start. Changes nothing."""
    problems = board.problems()
    for problem in problems:
        logger.error("Board: %s", problem)
    if problems:
        return False
    agent.profile_id()
    logger.info("Connected to Notion, OpenHands and %s", pull_requests.repository())
    tasks = board.tasks()
    ready = [task for task in tasks if task.status == Status.TO_DO]
    for task in ready:
        logger.info("To Do: %s", task.title or "(no title)")
    if not ready:
        logger.info("No tasks are To Do")
    waiting = sum(1 for task in tasks if task.status in WAITING)
    logger.info("Waiting for you: %s", waiting)
    return True


def run_safely(action: Callable[[], bool]) -> int:
    try:
        return 0 if action() else 1
    except (ServiceError, StateError) as error:
        logger.error("%s", error)
    except (KeyError, IndexError, TypeError, ValueError, StopIteration) as error:
        logger.error("Unexpected response: %s", type(error).__name__)
    return 1


def _run(is_check: bool) -> bool:
    try:
        notion_token = os.environ["NOTION_TOKEN"]
        database_id = os.environ["NOTION_DATABASE_ID"]
        view_id = os.environ["NOTION_VIEW_ID"]
        repository = os.environ["TASK_REPOSITORY"]
        ui_host = os.environ["UI_HOST"]
        openhands_key = os.environ["LOCAL_BACKEND_API_KEY"]
    except KeyError as error:
        raise ServiceError(f"{error.args[0]} is not set") from None
    notion_headers = {
        "Authorization": f"Bearer {notion_token}",
        "Notion-Version": API_VERSION,
    }
    with (
        httpx.Client(
            base_url=API_URL, headers=notion_headers, timeout=TIMEOUT_SECONDS
        ) as notion,
        httpx.Client(
            base_url=OPENHANDS_URL,
            headers={"X-Session-API-Key": openhands_key},
            timeout=TIMEOUT_SECONDS,
        ) as openhands,
        httpx.Client(base_url=GITHUB_URL, timeout=TIMEOUT_SECONDS) as github,
    ):
        board = Board(notion, database_id, view_id)
        agent = Agent(openhands)
        pull_requests = PullRequests(github, repository, TOKEN_PATH)
        if is_check:
            return check(board, agent, pull_requests)
        store = Store(Path(os.environ["STATE_DIRECTORY"]))
        now = datetime.now(UTC)
        Station(board, agent, pull_requests, store, ui_host, now).run_pass()
        return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="change nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger.setLevel(logging.INFO)
    return run_safely(lambda: _run(args.check))


if __name__ == "__main__":
    sys.exit(main())
