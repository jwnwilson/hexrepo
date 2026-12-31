"""Finds the comments that approve a pull request, and records them on GitHub.

An approval counts if the owner wrote it in Notion, or gave it on a task board.

An agent can fake the second kind: Pi Roam's can read the token that signs what is
written on its board, and OpenHands' may be able to use the owner's login. The owner
chose this on 2026-12-31, knowing that. The pull request's checks must still pass.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace

from harness_helper.domain.errors import Refused, ServiceError
from harness_helper.domain.interfaces import Approver, LookStore, PullRequests, Reviews
from harness_helper.domain.models import (
    OWNER,
    Comment,
    Look,
    Page,
    PullRequest,
    Version,
)
from harness_helper.domain.pulls import clean_link, find_pull, is_link_to
from harness_helper.domain.rules import is_approval

NAME = "Approvals"
REVIEW = "The owner approved this commit on the task."
ON_GITHUB = "You can always approve the pull request on GitHub instead."
NOT_SET_UP = f"Approving with a comment isn't set up yet. {ON_GITHUB}"
NOT_THE_OWNER = (
    "This approval doesn't count, because only the owner can approve. If that is you, "
    f"the Notion connection may not be allowed to read your name. {ON_GITHUB}"
)
NOT_READY = (
    "There is nothing to approve: the task has no open pull request into main that is "
    "ready for review. If the work is in another one, correct the task's Pull request "
    "link, then comment approve again."
)
LOOK_AGAIN = (
    "Not approved yet. The code or the link changed since this task went to In Review, "
    "or it only just went there. Look at the pull request as it is now, then "
    "comment approve again."
)
WRONG_LINK = (
    "Not approved. The task doesn't link to an open pull request that the agents can "
    "use, so you may have looked at another one. Correct the task's Pull request "
    "link, then comment approve again."
)
RECORDED = "Approved "  # Starts the answer to one that worked
REFUSED = f"GitHub refused the approval. {ON_GITHUB}"

SHORT_COMMIT = 7
KEEP_AWAY = 500  # Tasks that left In Review and may come back

logger = logging.getLogger(__name__)


def approved(pull: PullRequest) -> str:
    return (
        f"{RECORDED}{pull.url} at commit {pull.head[:SHORT_COMMIT]}. It is merged once "
        "its checks pass."
    )


def _link(page: Page) -> str | None:
    return clean_link(page.pull_request or "") or page.pull_request


def _version(page: Page, pull: PullRequest | None) -> Version:
    link = _link(page)
    return (link, pull.url, pull.head) if pull else (link, None, None)


@dataclass(frozen=True)
class Approvals:
    """Each pass compares every task In Review with how it was before.

    `approver` is None until the owner set it up. `owner` is a Notion user ID.
    """

    board: Reviews
    pull_requests: PullRequests
    approver: Approver | None
    owner: str
    store: LookStore

    def run_pass(self) -> None:
        known = self.store.load()
        found = {
            page.page_id: self._look(page, known.get(page.page_id))
            for page in self.board.in_review()
        }
        away = [
            (page_id, replace(look, is_away=True))
            for page_id, look in known.items()
            if page_id not in found
        ]
        here = {page_id: look for page_id, look in found.items() if look}
        looks = {**dict(away[-KEEP_AWAY:]), **here}
        if looks != known:
            self.store.save(looks)

    def _look(self, page: Page, saved: Look | None) -> Look | None:
        known = _on_return(saved, _link(page))
        try:
            # In this order. A push after this line makes GitHub ignore the approval
            pull = find_pull(self.pull_requests, page.page_id, page.pull_request)
            comments = self.board.comments(page.page_id)
            version = _version(page, pull)
            is_same = known is not None and known.version == version
            answer = None
            if approval := _new_approval(comments, known):
                answer = self._answer(approval, page, pull, is_same)
            if answer:
                self.board.comment_as(page.page_id, answer, NAME)
        except ServiceError as error:
            # Keeps what it knew, so the next pass tries again
            logger.warning("Could not check a task. %s", error)
            return saved
        is_known = known is None or is_same or answer == LOOK_AGAIN
        seen = frozenset(comment.id for comment in comments)
        if known is None or is_known:
            return Look(version, seen, _link(page))
        return Look(None, seen, known.link)

    def _answer(
        self,
        approval: Comment,
        page: Page,
        pull: PullRequest | None,
        is_same: bool,
    ) -> str:
        """Approves the pull request, or says why not."""
        if self.approver is None:
            return NOT_SET_UP
        if not self._is_from_owner(approval):
            return NOT_THE_OWNER
        if pull is None or not _is_ready(pull):
            return NOT_READY
        if self.pull_requests.is_approved(pull):
            return approved(pull)
        if not is_link_to(page.pull_request, pull):
            return WRONG_LINK
        return _approve(self.approver, pull) if is_same else LOOK_AGAIN

    def _is_from_owner(self, comment: Comment) -> bool:
        """What a task board writes comes from its connection, signed with a name."""
        if not comment.signed:
            return comment.user_id == self.owner
        return comment.signed in (OWNER, self.board.name_of_user(self.owner))


def _on_return(known: Look | None, link: str | None) -> Look | None:
    """What still counts when a task comes back to In Review.

    The agent's new code is shown as ready, so that starts afresh. Another link isn't:
    a task board can change it, and move the task out and back to hide that.
    """
    if known is None or not known.is_away:
        return known
    return None if known.link == link else replace(known, version=None, is_away=False)


def _new_approval(comments: Sequence[Comment], known: Look | None) -> Comment | None:
    """Only the last comment, so that a later one takes it back."""
    if not comments:
        return None
    last = comments[-1]
    is_old = known is not None and last.id in known.comments
    return None if is_old or last.is_ours or not is_approval(last.text) else last


def _is_ready(pull: PullRequest) -> bool:
    return pull.is_open and pull.is_for_main and not pull.is_draft


def _approve(approver: Approver, pull: PullRequest) -> str:
    """Returns what to tell the owner."""
    try:
        approver.approve(pull, REVIEW)
    except Refused as error:
        logger.warning("%s was not approved. %s", pull.url, error)
        return REFUSED
    logger.info("Approved %s", pull.url)
    return approved(pull)
