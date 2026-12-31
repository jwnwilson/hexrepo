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
from typing import TextIO

from notion_station.agents import Tool
from notion_station.board import NOT_SET_UP, VIEW_UNKNOWN, handle, problem
from notion_station.calls import NotFound, ServiceError
from notion_station.service import check, connect, run_command, setting, view_choice
from notion_station.state import StateError, Store
from notion_station.station import Station

NAME = "Pi Roam"
TOKEN_PATH = Path("/run/harness/github-token")
# The agent's Docker sees only the projects folder
WORK_FOLDER = "/home/pi/projects/tasks"

# The same words are in projects/pi_roam/image/notion-tasks

logger = logging.getLogger(__name__)


class PiRoamAgent:
    def __init__(self, answers: TextIO, questions: TextIO) -> None:
        self._answers = answers
        self._questions = questions

    def _ask(self, question: str, conversation_id: str, **values: str) -> object:
        body = {"ask": question, "conversation": conversation_id, **values}
        self._questions.write(json.dumps(body) + "\n")
        self._questions.flush()
        try:
            answer = json.loads(self._answers.readline())
        except ValueError:
            raise ServiceError("Pi Roam sent an unexpected answer") from None
        match answer:
            case {"ok": value}:
                return value
            case {"error": "not_found"}:
                raise NotFound("Pi Roam has no such session")
        raise ServiceError(f"Pi Roam could not answer: {question}")

    def status(self, conversation_id: str) -> str | None:
        status = self._ask("status", conversation_id)
        if status is None or isinstance(status, str):
            return status
        raise ServiceError("Pi Roam sent an unexpected status")

    def start(self, conversation_id: str, folder: str, prompt: str, title: str) -> None:
        self._ask("start", conversation_id, folder=folder, text=prompt, title=title)

    def send(self, conversation_id: str, text: str) -> None:
        self._ask("send", conversation_id, text=text)

    def resume(self, conversation_id: str) -> None:
        """Nothing to do: Pi Roam always answers a message it has taken."""

    def has_message(self, conversation_id: str, text: str, since: datetime) -> bool:
        found = self._ask(
            "has_message", conversation_id, text=text, since=since.isoformat()
        )
        return found is True

    def stop(self, conversation_id: str) -> None:
        self._ask("stop", conversation_id)

    def rename(self, conversation_id: str, title: str) -> None:
        self._ask("rename", conversation_id, title=title)

    def last_message(self, conversation_id: str) -> str:
        message = self._ask("last_message", conversation_id)
        if isinstance(message, str):
            return message
        raise ServiceError("Pi Roam sent an unexpected last message")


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
        store = Store(Path(setting("STATE_DIRECTORY")))
        now = datetime.now(UTC)
        Station(board, agent, pull_requests, store, tool, now).run_pass()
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
            store = Store(Path(setting("STATE_DIRECTORY")))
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
