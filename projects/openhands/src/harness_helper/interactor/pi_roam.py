"""Runs the task rules for Pi Roam, one pass at a time.

The Pi Roam plugin starts this every 30 seconds and answers its questions about
sessions: one JSON object per line, on standard output and input.

With --board it answers one request of the task board instead, the same way.
"""

import json
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from harness_helper.adaptor.files import FileStore
from harness_helper.adaptor.pi_roam import PiRoamAgent
from harness_helper.domain.errors import ServiceError, StateError
from harness_helper.domain.models import Tool
from harness_helper.domain.task_board import NOT_SET_UP, VIEW_UNKNOWN, handle, problem
from harness_helper.domain.task_runner import TaskRunner
from harness_helper.interactor.connections import (
    check,
    connect,
    run_command,
    setting,
    view_choice,
)

NAME = "Pi Roam"
TOKEN_PATH = Path("/run/harness/github-token")
# The agent's Docker sees only the projects folder
WORK_FOLDER = "/home/pi/projects/tasks"

# The same words are in projects/pi_roam/image/notion-tasks

logger = logging.getLogger(__name__)


def _run(is_check: bool) -> bool:
    with connect(TOKEN_PATH) as (board, pull_requests):
        tool = Tool(
            name=NAME,
            conversation_url=(
                f"https://{setting('UI_HOST')}/x/hexrepo.agent-tasks/session"
            ),
            work_folder=WORK_FOLDER,
        )
        if is_check:
            return check(board, pull_requests, tool, lambda: None)
        agent = PiRoamAgent(sys.stdin, sys.stdout)
        store = FileStore(Path(setting("STATE_DIRECTORY")))
        now = datetime.now(UTC)
        TaskRunner(board, agent, pull_requests, store, tool, now).run_pass()
        return True


def _answer_board() -> int:
    """The answer says what went wrong, so this always ends well."""
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    try:
        request = json.loads(sys.stdin.readline())
    except ValueError:
        request = None
    try:
        choice = view_choice(setting("NOTION_VIEW_ID"))
        with connect(TOKEN_PATH, choice.view_id_for(request)) as (board, _):
            store = FileStore(Path(setting("STATE_DIRECTORY")))
            now = datetime.now(UTC)
            is_on = store.is_switched_on
            answer = handle(request, board, is_on, now, NAME, choice.save)
    except ServiceError as error:
        logger.error("%s", error)
        answer = problem("unavailable", NOT_SET_UP)
    except StateError as error:
        logger.error("%s", error)
        answer = problem("unavailable", VIEW_UNKNOWN)
    print(json.dumps(answer), flush=True)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if list(args) == ["--board"]:
        return _answer_board()
    return run_command(_run, __doc__, argv)


if __name__ == "__main__":
    sys.exit(main())
