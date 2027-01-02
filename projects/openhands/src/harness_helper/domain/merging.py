"""Merges what the owner approved, and closes the task."""

import logging
from dataclasses import dataclass

from harness_helper.domain import prompts
from harness_helper.domain.errors import Refused, ServiceError
from harness_helper.domain.interfaces import PullRequests, Tasks
from harness_helper.domain.models import Checks, PullRequest, Status, Task
from harness_helper.domain.pulls import find_pull

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Merger:
    board: Tasks
    pull_requests: PullRequests

    def settle(self, task: Task) -> Status:
        """Moves a task In Review on, if it can. Returns where it is now."""
        pull = find_pull(self.pull_requests, task.page_id, task.pull_request)
        if pull is None:
            return Status.IN_REVIEW
        if pull.is_merged:
            return self._done(task)
        if not pull.is_open:
            return self._block(task, prompts.CLOSED_BY_HAND)
        if not pull.is_for_main:
            return self._block(task, prompts.WRONG_BRANCH)
        if not self.pull_requests.is_approved(pull):
            return Status.IN_REVIEW
        if pull.is_draft:
            return self._mark_ready(task, pull)
        match self.pull_requests.checks(pull):
            case Checks.RUNNING:
                return Status.IN_REVIEW
            case Checks.FAILED:
                return self._block(task, prompts.CHECK_FAILED)
            case Checks.PASSED:
                return self._merge(task, pull)

    def _mark_ready(self, task: Task, pull: PullRequest) -> Status:
        """The owner approved a draft as it is. Merged in a later pass, because this
        can start more checks."""
        try:
            self.pull_requests.mark_ready(pull)
        except Refused as error:
            logger.warning("%s stays a draft. %s", pull.url, error)
            return self._block(task, prompts.STILL_A_DRAFT)
        return Status.IN_REVIEW

    def _merge(self, task: Task, pull: PullRequest) -> Status:
        try:
            self.pull_requests.merge(pull)
        except Refused as error:
            logger.warning("%s was not merged. %s", pull.url, error)
            return self._block(task, prompts.REFUSED)
        logger.info("Merged %s", pull.url)
        return self._done(task)

    def _done(self, task: Task) -> Status:
        self.board.update(task.page_id, Status.DONE)
        return Status.DONE

    def _block(self, task: Task, reason: str) -> Status:
        # The status first, so a failure here can't repeat the comment every pass
        self.board.update(task.page_id, Status.BLOCKED)
        try:
            self.board.comment(task.page_id, reason)
        except ServiceError as error:
            logger.warning("Could not say why a task is Blocked. %s", error)
        return Status.BLOCKED
