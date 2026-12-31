"""Finds the comments that approve a pull request, and records them on GitHub.

An approval counts only if the owner wrote it in Notion itself. The task boards can't
be trusted with it, because an agent may be able to use the owner's login there.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from notion_station.calls import Refused, ServiceError
from notion_station.github import PullRequest, PullRequests
from notion_station.notion import Board, Page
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
    "Not approved yet. The code or the link changed since this task went to In Review, "
    "or this service had just started. Look at the pull request as it is now, then "
    "comment approve again."
)
WRONG_LINK = (
    "Not approved. The task doesn't link to the pull request from this task's own "
    f"branch, so you may have looked at another one. {ON_GITHUB}"
)
REFUSED = f"GitHub refused the approval. {ON_GITHUB}"

SHORT_COMMIT = 7

logger = logging.getLogger(__name__)

# The link on the task, then the pull request and its latest commit
Version = tuple[str | None, str | None, str | None]


@dataclass(frozen=True)
class Look:
    """What is known about a task since it went to In Review."""

    # None once it changed, because the owner may have read what was there before.
    # That lasts until they were told to look again
    version: Version | None
    comments: frozenset[str]


def approved(pull: PullRequest) -> str:
    return (
        f"Approved {pull.url} at commit {pull.head[:SHORT_COMMIT]}. It is merged once "
        "its checks pass."
    )


def _version(page: Page, pull: PullRequest | None) -> Version:
    link = page.pull_request
    return (link, pull.url, pull.head) if pull else (link, None, None)


class Watcher:
    """Each pass compares every task In Review with how it was before."""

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
        pages = self._board.in_review()
        if not pages:
            return {}
        pulls = self._connect()
        found = {
            page.page_id: self._look(page, looks.get(page.page_id), pulls)
            for page in pages
        }
        return {page_id: look for page_id, look in found.items() if look}

    def _look(
        self, page: Page, known: Look | None, pulls: PullRequests | None
    ) -> Look | None:
        try:
            # In this order. A push after this line makes GitHub ignore the approval
            pull = pulls.latest(branch_name(page.page_id)) if pulls else None
            comments = self._board.comments(page.page_id)
            version = _version(page, pull)
            is_same = known is not None and known.version == version
            answer = None
            if approval := _new_approval(comments, known):
                answer = self._answer(approval, page, pulls, pull, is_same)
            if answer:
                self._board.comment_as(page.page_id, answer, NAME)
        except ServiceError as error:
            # Keeps what it knew, so the next pass tries again
            logger.warning("Could not check a task. %s", error)
            return known
        is_known = known is None or is_same or answer == LOOK_AGAIN
        seen = frozenset(comment.id for comment in comments)
        return Look(version if is_known else None, seen)

    def _answer(
        self,
        approval: Comment,
        page: Page,
        pulls: PullRequests | None,
        pull: PullRequest | None,
        is_same: bool,
    ) -> str | None:
        """Approves the pull request, or says why not."""
        if pulls is None:
            return NOT_SET_UP
        if approval.user_id != self._owner or approval.signed:
            return NOT_HERE
        if pull is None or not _is_ready(pull):
            return NOT_READY
        if pulls.is_approved(pull):
            return None
        if page.pull_request != pull.url:
            return WRONG_LINK
        return _approve(pulls, pull) if is_same else LOOK_AGAIN


def _new_approval(comments: Sequence[Comment], known: Look | None) -> Comment | None:
    """Only the last comment, so that a later one takes it back."""
    if not comments:
        return None
    last = comments[-1]
    is_old = known is not None and last.id in known.comments
    return None if is_old or last.is_ours or not is_approval(last.text) else last


def _is_ready(pull: PullRequest) -> bool:
    return pull.is_open and pull.is_for_main and not pull.is_draft


def _approve(pulls: PullRequests, pull: PullRequest) -> str:
    """Returns what to tell the owner."""
    try:
        pulls.approve(pull, REVIEW)
    except Refused as error:
        logger.warning("%s was not approved. %s", pull.url, error)
        return REFUSED
    logger.info("Approved %s", pull.url)
    return approved(pull)
