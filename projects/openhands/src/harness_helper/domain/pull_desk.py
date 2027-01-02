"""Approves a pull request by its number, so also one that no task is about.

The owner does that in the board's list of pull requests, or asks an agent of Pi Roam to
in the chat, which then runs `approve-pr`. Nothing here can tell who asked that agent.
The approval says where it came from, so that `PullMerger` merges only these.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from harness_helper.domain.approval_desk import (
    CODE_CHANGED,
    NOT_SET_UP,
    NOT_THE_OWNER,
    NOTHING_READY,
    ApprovalDesk,
    NotApproved,
)
from harness_helper.domain.approvals import REVIEW as TASK_REVIEW
from harness_helper.domain.approvals import SHORT_COMMIT
from harness_helper.domain.errors import ServiceError
from harness_helper.domain.interfaces import Approver
from harness_helper.domain.models import Offer, Page, PullOffer, PullRequest, Status
from harness_helper.domain.pulls import find_pull, is_link_to
from harness_helper.domain.rules import page_id_of

REVIEW = "The owner approved this commit without a task."
NOT_WAITING = "Its task doesn't wait for you now, so there is nothing to approve yet."
OTHER_PULL = "Its task is about another pull request. Approve that one instead."
STILL_A_DRAFT = (
    "It is a draft that its task's agent still works on. Once it is marked as ready, "
    "approve it again."
)


def _approved(pull: PullRequest) -> Offer:
    commit = pull.head[:SHORT_COMMIT]
    hint = f"Approved at commit {commit}. It is merged once its checks pass."
    return Offer(False, hint, pull.head)


def _shown(pull: PullRequest, offer: Offer) -> PullOffer:
    return PullOffer(pull.number, pull.title, pull.url, offer)


@dataclass(frozen=True)
class PullDesk:
    tasks: ApprovalDesk

    def pulls(self) -> tuple[PullOffer, ...]:
        """Those that no task is about. The others are on the board."""
        self._approver()
        active = self.tasks.board.active()
        return tuple(
            _shown(pull, self._offer(pull))
            for pull in self.tasks.pull_requests.open()
            if pull.is_for_main and _task_of(pull, active) is None
        )

    def look_at(self, number: int) -> PullOffer:
        pull = self._pull(number)
        page_id = _task_of(pull, self.tasks.board.active())
        offer = (
            self._offer(pull) if page_id is None else self._task_offer(page_id, pull)
        )
        return _shown(pull, offer)

    def approve(
        self,
        number: int,
        commit: str,
        email: str | None,
        is_too_late: Callable[[], bool] = lambda: False,
    ) -> PullOffer:
        """Like `ApprovalDesk.approve`, which does this if its task waits."""
        approver, pull = self._approver(), self._pull(number)
        if pull.head != commit:
            raise NotApproved(CODE_CHANGED)
        page_id = _task_of(pull, self.tasks.board.active())
        if page_id is None:
            offer, review = self._offer(pull), REVIEW
        else:
            offer, review = self._task_offer(page_id, pull), TASK_REVIEW
            if not self._is_at_work(page_id):
                self.tasks.approve(page_id, commit, email, is_too_late)
                return _shown(pull, _approved(pull))
        if not self.tasks.is_owner(email):
            raise NotApproved(NOT_THE_OWNER)
        if offer.is_open:
            if is_too_late():
                raise ServiceError("Too slow, so nothing was approved")
            self.tasks.record(approver, pull, review)
        return _shown(pull, _approved(pull))

    def _approver(self) -> Approver:
        """First, because without one GitHub can't be asked either."""
        if self.tasks.approver is None:
            raise NotApproved(NOT_SET_UP.hint)
        return self.tasks.approver

    def _pull(self, number: int) -> PullRequest:
        self._approver()
        pull = self.tasks.pull_requests.at(number)
        if pull is None or not pull.is_open or not pull.is_for_main:
            raise NotApproved(NOTHING_READY)
        return pull

    def _offer(self, pull: PullRequest) -> Offer:
        # Another approval of it, such as on GitHub, wouldn't get it merged
        if REVIEW in self.tasks.pull_requests.approvals(pull):
            return _approved(pull)
        hint = f"Merges commit {pull.head[:SHORT_COMMIT]}, once its checks pass."
        return Offer(True, hint, pull.head)

    def _is_at_work(self, page_id: str) -> bool:
        return self.tasks.board.any_page(page_id).status == Status.IN_PROGRESS

    def _task_offer(self, page_id: str, pull: PullRequest) -> Offer:
        if self._is_at_work(page_id):
            return self._offer_at_work(page_id, pull)
        offer = self.tasks.look(page_id)
        if offer.commit is None:
            raise NotApproved(offer.hint or NOT_WAITING)
        if offer.commit != pull.head:
            raise NotApproved(OTHER_PULL)
        return offer

    def _offer_at_work(self, page_id: str, pull: PullRequest) -> Offer:
        """Asking a task's own agent to approve sets the task to In Progress. It goes to
        In Review after that turn, and only then is it merged."""
        link = self.tasks.board.any_page(page_id).pull_request
        its_own = find_pull(self.tasks.pull_requests, page_id, link)
        if its_own is None or its_own.number != pull.number:
            raise NotApproved(OTHER_PULL)
        if pull.is_draft:
            raise NotApproved(STILL_A_DRAFT)
        if self.tasks.pull_requests.is_approved(pull):
            return _approved(pull)
        commit = pull.head[:SHORT_COMMIT]
        hint = f"Merges commit {commit}, once its agent is done and its checks pass."
        return Offer(True, hint, pull.head)


def _task_of(pull: PullRequest, active: Iterable[Page]) -> str | None:
    """Of its own branch, or one that links to it."""
    linked = (page.page_id for page in active if is_link_to(page.pull_request, pull))
    return page_id_of(pull.branch) or next(linked, None)
