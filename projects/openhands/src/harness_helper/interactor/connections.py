"""What the command of every tool shares: settings, connections and errors."""

import argparse
import logging
import os
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from functools import partial
from pathlib import Path

import httpx

from harness_helper.adaptor import github, notion
from harness_helper.adaptor.files import ViewChoice
from harness_helper.adaptor.github import GitHubPullRequests, token_in
from harness_helper.adaptor.notion import NotionBoard
from harness_helper.domain.errors import ServiceError, StateError
from harness_helper.domain.models import WAITING, Status, Tool

NO_NAMES = (
    "Messages show Someone instead of names. To show them, allow the Notion connection "
    "to read user information."
)
NO_CLOSED = (
    "Tasks can't be closed yet. To allow it, add Closed as an option in the Status "
    "column."
)
TIMEOUT_SECONDS = 60

logger = logging.getLogger("harness_helper")


def setting(name: str) -> str:
    if value := os.environ.get(name):
        return value
    raise ServiceError(f"{name} is not set")


def view_choice(view_setting: str) -> ViewChoice:
    """On the cluster it has a folder of its own, because the board may not write to
    the service's."""
    folder = os.environ.get("VIEW_DIRECTORY") or setting("STATE_DIRECTORY")
    return ViewChoice(Path(folder), view_setting)


def notion_client(token: str, timeout: float = TIMEOUT_SECONDS) -> httpx.Client:
    headers = {
        "Authorization": f"Bearer {token}",
        "Notion-Version": notion.API_VERSION,
    }
    return httpx.Client(base_url=notion.API_URL, headers=headers, timeout=timeout)


@contextmanager
def connect(
    token_path: Path, tool_name: str, view_id: str | None = None
) -> Iterator[tuple[NotionBoard, GitHubPullRequests]]:
    """To the view that the owner chose, unless `view_id` is another."""
    token = setting("NOTION_TOKEN")
    database_id = setting("NOTION_DATABASE_ID")
    view_id = view_id or view_choice(setting("NOTION_VIEW_ID")).view_id()
    repository = setting("TASK_REPOSITORY")
    with (
        notion_client(token) as board,
        httpx.Client(base_url=github.API_URL, timeout=TIMEOUT_SECONDS) as pulls,
    ):
        yield (
            NotionBoard(board, database_id, view_id, tool_name),
            GitHubPullRequests(pulls, repository, token_in(token_path)),
        )


def check(
    board: NotionBoard,
    pull_requests: GitHubPullRequests,
    tool: Tool,
    verify_agent: Callable[[], object],
) -> bool:
    """Tests every connection and lists what would start. Changes nothing."""
    problems = board.problems()
    for problem in problems:
        logger.error("Board: %s", problem)
    if problems:
        return False
    verify_agent()
    logger.info("Connected to Notion, %s and %s", tool.name, pull_requests.repository())
    if not board.reads_names():
        logger.info(NO_NAMES)
    if not board.has_closed():
        logger.info(NO_CLOSED)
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


def run_all(jobs: Iterable[Callable[[], None]]) -> bool:
    """Every one, even after another failed. Returns whether all went well."""

    def run(job: Callable[[], None]) -> bool:
        job()
        return True

    results = tuple(run_safely(partial(run, job)) for job in jobs)
    return not any(results)


def run_command(
    run: Callable[[bool], bool], description: str | None, argv: Sequence[str] | None
) -> int:
    """`run` gets whether to only check."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--check", action="store_true", help="change nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logger.setLevel(logging.INFO)
    return run_safely(lambda: run(args.check))
