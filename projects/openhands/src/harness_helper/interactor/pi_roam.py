"""Runs the task rules for Pi Roam, one pass at a time.

The Pi Roam plugin starts this every 30 seconds and answers its questions about
sessions: one JSON object per line, on standard output and input.

With --board it answers one request of the task board instead, the same way. With
--approve it is the command `approve-pr`, for the agents.
"""

import json
import logging
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from harness_helper.adaptor.approval_desk import desk_at
from harness_helper.adaptor.files import FileStore, ProjectChoice
from harness_helper.adaptor.pi_roam import PiRoamAgent
from harness_helper.domain.errors import ServiceError, StateError
from harness_helper.domain.models import CONVERSATION_PATHS, PI_ROAM, Tool
from harness_helper.domain.projects import default_for
from harness_helper.domain.task_board import NOT_SET_UP, VIEW_UNKNOWN, handle, problem
from harness_helper.domain.task_runner import TaskRunner
from harness_helper.interactor.approve_pr import approve_pr
from harness_helper.interactor.connections import (
    check,
    connect,
    run_command,
    setting,
    view_choice,
)

TOKEN_PATH = Path("/run/harness/github-token")
# The agent's Docker sees only the projects folder
WORK_FOLDER = "/home/pi/projects/tasks"

# In projects/openhands/infra/k3s/app/board.yaml. The key can't be here, because the
# agent can read everything in this pod
APPROVALS_URL = "http://board.openhands:8011"

# The same words are in projects/pi_roam/image/notion-tasks

logger = logging.getLogger(__name__)


def _projects(folder: Path) -> ProjectChoice:
    return ProjectChoice(folder, default_for(setting("TASK_REPOSITORY")))


def _run(is_check: bool) -> bool:
    state_folder = Path(setting("STATE_DIRECTORY"))
    with connect(TOKEN_PATH, PI_ROAM) as (board, pull_requests):
        tool = Tool(
            name=PI_ROAM,
            conversation_url=f"https://{setting('UI_HOST')}{CONVERSATION_PATHS[PI_ROAM]}",
            work_folder=WORK_FOLDER,
            default_project=_projects(state_folder).default(),
            # Only OpenHands has the key that approves, and not every cluster has it
            merges_approved=os.environ.get("MERGES_APPROVED") != "false",
        )
        if is_check:
            return check(board, pull_requests, tool, lambda: None)
        agent = PiRoamAgent(sys.stdin, sys.stdout)
        store = FileStore(state_folder)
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
        view_id = choice.view_id_for(request)
        with connect(TOKEN_PATH, PI_ROAM, view_id) as (board, _):
            folder = Path(setting("STATE_DIRECTORY"))
            answer = handle(
                request,
                board,
                FileStore(folder),
                datetime.now(UTC),
                PI_ROAM,
                choice.save,
                desk=desk_at(APPROVALS_URL),
                projects=_projects(folder),
            )
    except ServiceError as error:
        logger.error("%s", error)
        answer = problem("unavailable", NOT_SET_UP)
    except StateError as error:
        logger.error("%s", error)
        answer = problem("unavailable", VIEW_UNKNOWN)
    print(json.dumps(answer), flush=True)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--board"]:
        return _answer_board()
    if args[:1] == ["--approve"]:
        return approve_pr(desk_at(APPROVALS_URL), args[1:])
    return run_command(_run, __doc__, argv)


if __name__ == "__main__":
    sys.exit(main())
