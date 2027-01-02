"""The harness helper for OpenHands: does each of its jobs once.

On the cluster a loop runs this every 30 seconds, and on Hetzner a systemd timer. The
agent never sees its secrets. To add a job, put its rules in `domain`, what it talks to
in `adaptor`, and one entry in `jobs`.
"""

import logging
import os
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from harness.agent_profile import BASE_URL
from harness.github_token import TOKEN_PATH
from harness_helper.adaptor.files import FileLooks, FileStore
from harness_helper.adaptor.github import API_URL, GitHubPullRequests
from harness_helper.adaptor.github_approver import (
    ApproverSettings,
    GitHubApprover,
    read_settings,
)
from harness_helper.adaptor.notion import NotionBoard
from harness_helper.adaptor.openhands import OpenHandsAgent
from harness_helper.domain.approvals import Approvals
from harness_helper.domain.models import CONVERSATION_PATHS, OPENHANDS, Tool
from harness_helper.domain.pull_merging import PullMerger
from harness_helper.domain.task_runner import TaskRunner
from harness_helper.interactor.connections import (
    TIMEOUT_SECONDS,
    check,
    connect,
    run_all,
    run_command,
    setting,
    view_choice,
)

WORK_FOLDER = "/home/agent/tasks"

logger = logging.getLogger("harness_helper")


@dataclass(frozen=True)
class Services:
    # In the view from the settings. The approvals need no view, so a problem with
    # the one chosen on the task board only stops the tasks
    board: NotionBoard
    pull_requests: GitHubPullRequests
    openhands: httpx.Client
    github: httpx.Client


def jobs(services: Services) -> tuple[Callable[[], None], ...]:
    """In order. One that fails doesn't stop the next."""
    return (
        # First, so that the tasks can merge what was approved
        lambda: _record_approvals(services),
        lambda: _run_tasks(services),
        lambda: _merge_without_task(services),
    )


def _state_folder() -> Path:
    return Path(setting("STATE_DIRECTORY"))


def _board_in_chosen_view(services: Services) -> NotionBoard:
    choice = view_choice(setting("NOTION_VIEW_ID"))
    return services.board.in_view(choice.view_id())


def _run_tasks(services: Services) -> None:
    TaskRunner(
        _board_in_chosen_view(services),
        OpenHandsAgent(services.openhands),
        services.pull_requests,
        FileStore(_state_folder()),
        _tool(),
        datetime.now(UTC),
    ).run_pass()


def _record_approvals(services: Services) -> None:
    """Also while tasks are paused, because it covers Pi Roam's too."""
    folder = os.environ.get("APPROVER_FOLDER")
    if not folder:
        return  # Only one server does this, or each approval would get two answers
    settings = read_settings(Path(folder))
    Approvals(
        services.board,
        services.pull_requests,
        _approver(services, settings) if settings else None,
        settings.owner if settings else "",
        FileLooks(_state_folder()),
    ).run_pass()


def _merge_without_task(services: Services) -> None:
    """Also while tasks are paused. Only on the server where these can be approved."""
    folder = os.environ.get("APPROVER_FOLDER")
    if folder and read_settings(Path(folder)):
        PullMerger(services.pull_requests).run_pass()


def _approver(services: Services, settings: ApproverSettings) -> GitHubApprover:
    repository = services.pull_requests.repository
    return GitHubApprover(services.github, settings, repository)


def _tool() -> Tool:
    return Tool(
        name=OPENHANDS,
        conversation_url=f"https://{setting('UI_HOST')}{CONVERSATION_PATHS[OPENHANDS]}",
        work_folder=WORK_FOLDER,
    )


def _openhands() -> httpx.Client:
    headers = {"X-Session-API-Key": setting("LOCAL_BACKEND_API_KEY")}
    return httpx.Client(base_url=BASE_URL, headers=headers, timeout=TIMEOUT_SECONDS)


@contextmanager
def _connect() -> Iterator[Services]:
    with (
        connect(TOKEN_PATH, OPENHANDS, setting("NOTION_VIEW_ID")) as (
            board,
            pull_requests,
        ),
        _openhands() as openhands,
        httpx.Client(base_url=API_URL, timeout=TIMEOUT_SECONDS) as github,
    ):
        yield Services(board, pull_requests, openhands, github)


def _check(services: Services) -> bool:
    agent = OpenHandsAgent(services.openhands)
    board = _board_in_chosen_view(services)
    if not check(board, services.pull_requests, _tool(), agent.profile_id):
        return False
    folder = os.environ.get("APPROVER_FOLDER")
    settings = read_settings(Path(folder)) if folder else None
    if settings is None:
        logger.info("Approving with a comment in Notion is not set up here")
        return True
    _approver(services, settings).verify()
    logger.info("Approving with a comment in Notion is set up")
    return True


def _run(is_check: bool) -> bool:
    with _connect() as services:
        if is_check:
            return _check(services)
        return run_all(jobs(services))


def main(argv: Sequence[str] | None = None) -> int:
    return run_command(_run, __doc__, argv)


if __name__ == "__main__":
    sys.exit(main())
