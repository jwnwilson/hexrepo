"""Takes tasks from Notion to a merged pull request, one pass at a time.

A systemd timer runs this every 30 seconds. The agent never sees the Notion token.
"""

import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import httpx

from harness.agent_profile import BASE_URL
from harness.github_token import TOKEN_PATH
from notion_station.agents import Tool
from notion_station.openhands import OpenHandsAgent
from notion_station.service import (
    TIMEOUT_SECONDS,
    check,
    connect,
    run_command,
    setting,
)
from notion_station.state import Store
from notion_station.station import Station

WORK_FOLDER = "/home/agent/tasks"


def _run(is_check: bool) -> bool:
    with connect(TOKEN_PATH) as (board, pull_requests), _openhands() as client:
        tool = Tool(
            name="OpenHands",
            conversation_url=f"https://{setting('UI_HOST')}/conversations",
            work_folder=WORK_FOLDER,
        )
        agent = OpenHandsAgent(client)
        if is_check:
            return check(board, pull_requests, tool, agent.profile_id)
        store = Store(Path(setting("STATE_DIRECTORY")))
        now = datetime.now(UTC)
        Station(board, agent, pull_requests, store, tool, now).run_pass()
        return True


def _openhands() -> httpx.Client:
    headers = {"X-Session-API-Key": setting("LOCAL_BACKEND_API_KEY")}
    return httpx.Client(base_url=BASE_URL, headers=headers, timeout=TIMEOUT_SECONDS)


def main(argv: Sequence[str] | None = None) -> int:
    return run_command(_run, __doc__, argv)


if __name__ == "__main__":
    sys.exit(main())
