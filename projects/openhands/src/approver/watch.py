"""Finds the comments that approve a pull request, and records them on GitHub.

An approval counts only if the owner wrote it in Notion itself. The task boards can't
be trusted with it, because an agent may be able to use the owner's login there.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from notion_station.calls import Refused, ServiceError
from notion_station.github import PullRequest, PullRequests
from notion_station.notion import Board
from notion_station.rules import Comment, branch_name, is_approval

NAME = "Approvals"
REVIEW = "The owner approved this commit with a comment on the task in Notion."
ON_GITHUB = "You can always approve the pull request on GitHub instead."
NOT_SET_UP = f"Approving with a comment isn't set up yet. {ON_GITHUB}"
NOT_HERE = (
    "This approval doesn't count. Only the owner can approve, with a comment written "
    f"in Notion itself and not on a task board. {ON_GITHUB}"
)
NOT_READY = (
    "There is nothing to approve: the task has no open pull request into main that is "
    "ready for review."
)
LOOK_AGAIN = (
    "Not approved yet. The code may have changed just before you wrote this, or this "
    "service had just started. Look at the pull request, then comment approve again."
)
REFUSED = f"GitHub refused the approval. {ON_GITHUB}"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Look:
    """What a task had in the last pass."""

    version: tuple[str, str] | None  # The pull request and its latest commit
    comments: frozenset[str]


def _version(pull: PullRequest | None) -> tuple[str, str] | None:
    return (pull.url, pull.head) if pull else None


class Watcher:
    """Each pass compares every task In Review with how it was in the last one."""

    def __init__(
        self,
        board: Board,
        connect: Callable[[], PullRequests | None],
        owner: str,
    ) -> None:
        self._board = board
        self._connect = connect
        self._owner = owner  # A Notion user ID

    def run_pass(self, looks: Mapping[str, Look]) -> Mapping[str, Look]:
        tasks = self._board.in_review()
        if not tasks:
            return {}
        pulls = self._connect()
        found = {
            task.page_id: self._look(task.page_id, looks.get(task.page_id), pulls)
            for task in tasks
        }
        return {page_id: look for page_id, look in found.items() if look}

    def _look(
        self,
        page_id: str,
        known: Look | None,
        pulls: PullRequests | None,
    ) -> Look | None:
        try:
            # In this order. A push after this line makes GitHub ignore the approval
            pull = pulls.latest(branch_name(page_id)) if pulls else None
            comments = self._board.comments(page_id)
            if approval := _new_approval(comments, known):
                self._act(page_id, approval, known, pulls, pull)
        except ServiceError as error:
            # Keeps what it knew, so the next pass tries again
            logger.warning("Could not check a task. %s", error)
            return known
        return Look(_version(pull), frozenset(comment.id for comment in comments))

    def _act(
        self,
        page_id: str,
        approval: Comment,
        known: Look | None,
        pulls: PullRequests | None,
        pull: PullRequest | None,
    ) -> None:
        answer: str | None
        if pulls is None:
            answer = NOT_SET_UP
        elif approval.user_id != self._owner or approval.signed:
            answer = NOT_HERE
        elif pull is None or not _is_ready(pull):
            answer = NOT_READY
        elif pulls.is_approved(pull):
            return
        elif known is None or known.version != _version(pull):
            answer = LOOK_AGAIN
        else:
            answer = _approve(pulls, pull)
        if answer:
            self._board.comment_as(page_id, answer, NAME)


def _new_approval(comments: Sequence[Comment], known: Look | None) -> Comment | None:
    """Only the last comment, so that a later one takes it back."""
    if not comments:
        return None
    last = comments[-1]
    is_old = known is not None and last.id in known.comments
    return None if is_old or last.is_ours or not is_approval(last.text) else last


def _is_ready(pull: PullRequest) -> bool:
    return pull.is_open and pull.is_for_main and not pull.is_draft


def _approve(pulls: PullRequests, pull: PullRequest) -> str | None:
    """Returns what to tell the owner if it fails for good."""
    try:
        pulls.approve(pull, REVIEW)
    except Refused as error:
        logger.warning("%s was not approved. %s", pull.url, error)
        return REFUSED
    logger.info("Approved %s", pull.url)
    return None
