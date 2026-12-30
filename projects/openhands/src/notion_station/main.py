"""Takes tasks from Notion to a pull request, one pass at a time.

A systemd timer runs this every two minutes. The agent never sees the Notion token.
"""

import argparse
import logging
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx

from harness.agent_profile import BASE_URL as OPENHANDS_URL
from harness.github_token import API_URL as GITHUB_URL
from harness.github_token import TOKEN_PATH
from notion_station.calls import NotFound, ServiceError
from notion_station.github import PullRequests
from notion_station.notion import API_URL, API_VERSION, Board, PageGone, Status
from notion_station.openhands import Agent
from notion_station.rules import Run, Step, branch_name, may_start, next_step
from notion_station.state import State, StateError, Store

TIMEOUT_SECONDS = 60
MAX_QUOTE = 1500
WORK_FOLDER = "/home/agent/tasks"
TRY_AGAIN = "To try again, update the task on this page and set Status to Ready."
CANNOT_READ = (
    "The task is too long, or has something the Notion connection can't open. "
    "Use plain text."
)
EMPTY = "The page is empty. Describe the change you want."

logger = logging.getLogger(__name__)


def build_prompt(title: str, text: str, branch: str, repository: str) -> str:
    return f"""Complete this task in https://github.com/{repository}.

<task title="{title}">
{text}
</task>

How to work:
- Clone the repository into this folder, or use the copy already here.
- Follow AGENTS.md if the repository has one.
- Work on the branch {branch}. If it is already on GitHub, continue from it.
- Write tests for the change and run the ones that cover it.
- Push the branch and open a draft pull request into main. If this branch already \
has an open pull request, update that one.
- The repository is public. Never put secrets or personal details in it.
- Never merge a pull request, and never push to main.
- If you need an answer first, don't guess. Finish with your question.
"""


def _quote(message: str) -> str:
    return f"The agent's last message:\n{message[:MAX_QUOTE]}" if message else ""


@dataclass(frozen=True)
class Station:
    board: Board
    agent: Agent
    pull_requests: PullRequests
    store: Store
    ui_host: str
    now: datetime

    def run_pass(self) -> None:
        state = self.store.load()
        try:
            if state.current:
                self._continue(state, state.current)
            elif self.store.is_switched_on() and may_start(state.starts, self.now):
                self._take_next(state)
        except PageGone:
            logger.warning("The task's page was deleted, so it was dropped")
            self.store.save(state.finish())

    def _take_next(self, state: State) -> None:
        tasks = self.board.ready_tasks()
        if not tasks:
            return
        task = tasks[0]
        text = self.board.read(task.page_id)
        if not text:
            reason = CANNOT_READ if text is None else EMPTY
            self.board.update(task.page_id, Status.BLOCKED)
            self._say(task.page_id, reason, TRY_AGAIN)
            return
        run = Run(task.page_id, task.title, str(uuid4()), self.now, is_launched=False)
        # Saved first, so a crash from here on continues this run
        started = state.start(run)
        self.store.save(started)
        self._launch(started, run, text)

    def _launch(self, state: State, run: Run, text: str) -> None:
        branch = branch_name(run.page_id)
        prompt = build_prompt(run.title, text, branch, self.pull_requests.repository())
        folder = f"{WORK_FOLDER}/{branch.rsplit('-', 1)[1]}"
        link = f"https://{self.ui_host}/conversations/{run.conversation_id}"
        self.board.update(run.page_id, Status.BUILDING, conversation=link)
        self.agent.start(run.conversation_id, folder, prompt)
        self.store.save(state.mark_launched())
        logger.info("Started session %s", run.conversation_id)

    def _continue(self, state: State, run: Run) -> None:
        status = self.agent.status(run.conversation_id)
        if status and not run.is_launched:
            self.store.save(state.mark_launched())
        decision = next_step(run, status, self.now)
        match decision.step:
            case Step.WAIT:
                return
            case Step.LAUNCH:
                text = self.board.read(run.page_id)
                if text:
                    self._launch(state, run, text)
                    return
                self._block(run, CANNOT_READ if text is None else EMPTY)
            case Step.DELIVER:
                self._deliver(run)
            case Step.STOP:
                self.agent.stop(run.conversation_id)
                self._block(run, decision.reason)
            case Step.BLOCK:
                self._block(run, decision.reason)
        self.store.save(state.finish())

    def _deliver(self, run: Run) -> None:
        link = self.pull_requests.find(branch_name(run.page_id))
        if link is None:
            self._block(run, "The agent finished without opening a pull request.")
            return
        self.board.update(run.page_id, Status.READY_FOR_YOU, pull_request=link)
        self._say(run.page_id, _quote(self._last_message(run)))
        logger.info("Session %s opened %s", run.conversation_id, link)

    def _block(self, run: Run, reason: str) -> None:
        self.board.update(run.page_id, Status.BLOCKED)
        logger.info("Session %s is blocked: %s", run.conversation_id, reason)
        self._say(run.page_id, reason, _quote(self._last_message(run)), TRY_AGAIN)

    def _last_message(self, run: Run) -> str:
        try:
            return self.agent.last_message(run.conversation_id)
        except NotFound:
            return ""
        except ServiceError as error:
            logger.warning("Could not read the last message. %s", error)
            return ""

    def _say(self, page_id: str, *parts: str) -> None:
        """The status is already set, so a failure here must not hold up the rest."""
        text = "\n\n".join(part for part in parts if part)
        if not text:
            return
        try:
            self.board.comment(page_id, text)
        except ServiceError as error:
            logger.warning("Could not comment on the task. %s", error)


def check(board: Board, agent: Agent, pull_requests: PullRequests) -> bool:
    """Tests every connection and lists what would start. Changes nothing."""
    problems = board.problems()
    for problem in problems:
        logger.error("Board: %s", problem)
    if problems:
        return False
    agent.profile_id()
    logger.info("Connected to Notion, OpenHands and %s", pull_requests.repository())
    tasks = board.ready_tasks()
    for task in tasks:
        logger.info("Ready: %s", task.title or "(no title)")
    if not tasks:
        logger.info("No tasks are Ready")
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
        board = Board(notion, database_id)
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
