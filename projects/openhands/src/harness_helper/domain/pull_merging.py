"""Merges the pull requests that the owner approved without a task."""

import logging
from dataclasses import dataclass

from harness_helper.domain.errors import ServiceError
from harness_helper.domain.interfaces import PullRequests
from harness_helper.domain.models import Checks, PullRequest
from harness_helper.domain.pull_desk import REVIEW

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PullMerger:
    """Remembers nothing, so it tries again in each pass until one is merged, or gets
    newer code, which takes the approval away."""

    pull_requests: PullRequests

    def run_pass(self) -> None:
        for pull in self.pull_requests.open():
            try:
                self._settle(pull)
            except ServiceError as error:
                # Such as conflicts. The others don't have to wait for it
                logger.warning("%s was not merged. %s", pull.url, error)

    def _settle(self, pull: PullRequest) -> None:
        # An approval on GitHub or of a task doesn't count. The owner may not expect a
        # merge after the first, and `Merger` does the second
        if not pull.is_for_main or REVIEW not in self.pull_requests.approvals(pull):
            return
        if pull.is_draft:
            # Merged in a later pass, because this can start more checks
            self.pull_requests.mark_ready(pull)
        elif self.pull_requests.checks(pull) is Checks.PASSED:
            self.pull_requests.merge(pull)
            logger.info("Merged %s", pull.url)
