"""Publishes an agent's branch, its pull request and its images."""

import logging
from dataclasses import dataclass
from urllib.parse import quote

from sandbox_github.domain.interfaces import Media, PullRequests, Repository
from sandbox_github.domain.models import (
    MediaRequest,
    PublishRequest,
    PullRequest,
    Refused,
)
from sandbox_github.domain.rules import check_media, check_publish, description

# A push can't be taken back, so a later failure mustn't read as "not published"
UNFINISHED = "Your commits are published, but the pull request isn't finished."
TRY_AGAIN = "Try again, which is safe, and tell the owner if it keeps happening."

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Publisher:
    repository: Repository
    pull_requests: PullRequests
    media: Media
    full_name: str  # owner/name

    def publish(self, request: PublishRequest, bundle: str | None) -> str:
        """Push the bundle, if any, then open or update the pull request.

        Returns the pull request's address.
        """
        checked = check_publish(request)
        if bundle is None:
            return self._change_text(checked)
        self.repository.publish(checked.branch, bundle)
        try:
            return self._open_or_update(checked)
        except Refused as error:
            raise Refused(f"{UNFINISHED} {error}") from None
        # Whatever went wrong, the agent must hear that the push arrived
        except Exception as error:  # noqa: BLE001
            # Only the type, because the text could hold a secret
            logger.error("The pull request failed: %s", type(error).__name__)
            raise Refused(f"{UNFINISHED} {TRY_AGAIN}") from None

    def add_media(self, request: MediaRequest, content: bytes) -> str:
        """Add the image to the branch's folder, and return Markdown that shows it."""
        checked = check_media(request)
        path = f"{checked.branch}/{checked.name}"
        commit = self.media.add(path, content)
        label = checked.name.rsplit(".", 1)[0]
        address = f"https://github.com/{self.full_name}/blob/{commit}/{quote(path)}"
        return f"![{label}]({address}?raw=true)"

    def _change_text(self, request: PublishRequest) -> str:
        pull = self.pull_requests.find_open(request.branch)
        if pull is None:
            raise Refused(
                f"There is no open pull request for {request.branch}, and no commits "
                "to open one with. Commit your work first."
            )
        return self._update(pull, request)

    def _open_or_update(self, request: PublishRequest) -> str:
        pull = self.pull_requests.find_open(request.branch)
        if pull is not None:
            return self._update(pull, request)
        opened = self.pull_requests.create(
            request.branch,
            request.title,
            description(request),
            is_draft=not request.is_ready,
        )
        return opened.url

    def _update(self, pull: PullRequest, request: PublishRequest) -> str:
        self.pull_requests.update(pull, request.title, description(request))
        # Never back to a draft, which only the person reviewing should do
        if request.is_ready and pull.is_draft:
            self.pull_requests.mark_ready(pull)
        return pull.url
