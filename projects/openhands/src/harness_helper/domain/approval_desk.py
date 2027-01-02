"""Approves a task's pull request on GitHub as soon as the owner asks, on a task board.

It holds what no agent may have, so the boards ask it from outside. An agent can still
ask in the owner's name: Pi Roam's can reach it, and OpenHands' may be able to use the
owner's login. The owner chose this on 2026-12-31, knowing that. So it only approves
the pull request of a task that waits for the owner, and its checks must still pass.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from harness_helper.domain.approvals import (
    NAME,
    ON_GITHUB,
    REFUSED,
    REVIEW,
    SHORT_COMMIT,
    approved,
)
from harness_helper.domain.errors import Refused, ServiceError
from harness_helper.domain.interfaces import Approver, DeskBoard, PullRequests
from harness_helper.domain.models import WAITING, Offer, Page, PullRequest, Status
from harness_helper.domain.pulls import find_pull, is_link_to

CLOSED_OFFER = Offer(is_open=False)
NOT_SET_UP = Offer(False, f"Approving here isn't set up yet. {ON_GITHUB}")
NOTHING_READY = "There is no open pull request into main to approve."
WRONG_LINK = Offer(
    False,
    "The task links to another pull request than its agent's latest. Correct the link "
    "to approve here.",
)
NOT_THE_OWNER = (
    "Only the owner can approve. If that is you, the Notion connection may not be "
    f"allowed to read your email address. {ON_GITHUB}"
)
CODE_CHANGED = "The code changed, so it wasn't approved. Look again, then approve it."

WENT_ON = (
    "The pull request is approved on GitHub, but the task's status changed meanwhile, "
    "so it was left as it is. It is merged once the task is In Review."
)

logger = logging.getLogger(__name__)


class NotApproved(Exception):
    """The message is for the owner."""


def _hint(page: Page, pull: PullRequest, is_approved: bool) -> str:
    name = f"pull request #{pull.number}"
    commit = pull.head[:SHORT_COMMIT]
    if page.status == Status.IN_REVIEW:
        if is_approved:
            return f"Approved. P{name[1:]} is merged once its checks pass."
        return f"Merges {name} at commit {commit}, once its checks pass."
    if is_approved:
        return (
            f"You approved {name} at commit {commit}, but it wasn't merged. Approve to "
            "try again."
        )
    return f"The agent waits for you. Approve to merge {name} as it is at commit {commit}, once its checks pass."


@dataclass(frozen=True)
class ApprovalDesk:
    """`approver` is None until the owner set it up. `owner` is a Notion user ID."""

    board: DeskBoard
    pull_requests: PullRequests
    approver: Approver | None
    owner: str

    def look(self, page_id: str) -> Offer:
        """What can be approved now."""
        return self._look(self.board.any_page(page_id))[0]

    def _look(self, page: Page) -> tuple[Offer, PullRequest | None]:
        if page.is_archived or page.status not in WAITING:
            return CLOSED_OFFER, None
        if self.approver is None:
            return NOT_SET_UP, None
        pull = find_pull(self.pull_requests, page.page_id, page.pull_request)
        if pull is None or not pull.is_open or not pull.is_for_main:
            # An agent that waits for an answer often has none yet
            is_missed = page.status == Status.IN_REVIEW
            return Offer(False, NOTHING_READY) if is_missed else CLOSED_OFFER, None
        if page.pull_request and not is_link_to(page.pull_request, pull):
            return WRONG_LINK, None
        is_approved = self.pull_requests.is_approved(pull)
        is_done = is_approved and page.status == Status.IN_REVIEW
        hint = _hint(page, pull, is_approved)
        return Offer(not is_done, hint, pull.head), pull

    def approve(
        self,
        page_id: str,
        commit: str,
        email: str | None,
        is_too_late: Callable[[], bool] = lambda: False,
    ) -> None:
        """`email` is None from a board that only the owner can use. Safe to repeat.
        `is_too_late` says whether the board stopped waiting for this."""
        page = self.board.any_page(page_id)
        offer, pull = self._look(page)
        if self.approver is None or pull is None:
            raise NotApproved(offer.hint or NOTHING_READY)
        if pull.head != commit:
            raise NotApproved(CODE_CHANGED)
        if not self.is_owner(email):
            raise NotApproved(NOT_THE_OWNER)
        if not offer.is_open:
            return
        if not self.pull_requests.is_approved(pull):
            if is_too_late():
                raise ServiceError("Too slow, so nothing was approved")
            self.record(self.approver, pull, REVIEW)
        if page.status != Status.IN_REVIEW or not page.pull_request:
            if self.board.any_page(page_id).status != page.status:
                raise NotApproved(WENT_ON)
            # Only then is it merged
            self.board.update(page_id, Status.IN_REVIEW, pull_request=pull.url)
        self._say(page_id, approved(pull))

    def is_owner(self, email: str | None) -> bool:
        if email is None:
            return True
        address = self.board.email_of_user(self.owner)
        return bool(address) and email.strip().casefold() == address

    def record(self, approver: Approver, pull: PullRequest, review: str) -> None:
        try:
            approver.approve(pull, review)
        except Refused as error:
            logger.warning("%s was not approved. %s", pull.url, error)
            raise NotApproved(REFUSED) from None
        logger.warning("Approved %s at %s", pull.url, pull.head)
        latest = self.pull_requests.at(pull.number)
        if latest is None or latest.head != pull.head:
            raise NotApproved(CODE_CHANGED)

    def _say(self, page_id: str, text: str) -> None:
        try:
            self.board.comment_as(page_id, text, NAME)
        except ServiceError as error:
            logger.warning("Could not comment on the task. %s", error)
