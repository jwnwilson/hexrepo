"""Closes tasks that won't be done, with their pull requests.

The agent only says that a task is dropped, in the last line of its message. It may have
no rights on Notion or GitHub, as in a sandbox that it shares with other people.
"""

import logging
import re
from collections.abc import Collection
from dataclasses import dataclass

from harness_helper.domain import prompts
from harness_helper.domain.errors import BadRequest, ServiceError
from harness_helper.domain.interfaces import PullRequests, Tasks
from harness_helper.domain.models import PullRequest, Status
from harness_helper.domain.pulls import find_pull
from harness_helper.domain.rules import branch_name

logger = logging.getLogger(__name__)
# Only as the last line, so that quoting it closes nothing. Agents may keep the quotes
# that it has in the skills
LAST_LINE = re.compile(r"(?:\A|\n)[ \t]*`?<!--\s*task:\s*closed\s*-->`?\s*\Z")


def read_last_words(message: str) -> tuple[str, bool]:
    """The message without that line, and whether it was there."""
    found = LAST_LINE.search(message)
    return (message[: found.start()].rstrip(), True) if found else (message, False)


@dataclass(frozen=True)
class Closer:
    board: Tasks
    pull_requests: PullRequests

    def close(self, page_id: str, link: str | None) -> tuple[Status, str]:
        """Sets the status. Returns it with what to tell the owner. The pull request is
        left to `close_pulls`, which also runs after a crash."""
        pull = find_pull(self.pull_requests, page_id, link)
        if pull and pull.is_merged:
            self.board.update(page_id, Status.DONE)
            return Status.DONE, prompts.MERGED_ALREADY
        try:
            self.board.update(page_id, Status.CLOSED)
        except BadRequest as error:
            logger.warning("Notion refused the status Closed. %s", error)
            self.board.update(page_id, Status.BLOCKED)
            return Status.BLOCKED, prompts.NO_CLOSED_STATUS
        return Status.CLOSED, _what_happens(page_id, pull)

    def close_pulls(self, known: Collection[str]) -> tuple[str, ...]:
        """For the known tasks that are Closed, whoever closed them. Returns those that
        need nothing more, so that a pull request opened again is left alone."""
        if not known:
            return ()
        try:
            closed = self.board.closed()
        except ServiceError as error:
            logger.warning("Could not look for closed tasks. %s", error)
            return ()
        return tuple(
            page_id
            for page_id in closed
            if page_id in known and self._close_pull(page_id)
        )

    def _close_pull(self, page_id: str) -> bool:
        """Only the task's own one: the owner may have linked somebody else's."""
        try:
            pull = self.pull_requests.latest(branch_name(page_id))
            if pull and pull.is_open:
                self.pull_requests.close(pull)
                logger.info("Closed %s", pull.url)
        except ServiceError as error:
            logger.warning("Could not close a pull request. %s", error)
            return False  # The next pass tries again
        return True


def _what_happens(page_id: str, pull: PullRequest | None) -> str:
    if pull is None or not pull.is_open:
        return prompts.CLOSED
    is_own = pull.branch == branch_name(page_id)
    return prompts.CLOSED_WITH_PULL if is_own else prompts.CLOSED_WITHOUT_PULL
