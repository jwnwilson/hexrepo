"""What publishing needs from Git and GitHub. Each raises Refused if it can't."""

from typing import Protocol

from sandbox_github.domain.models import PullRequest


class Repository(Protocol):
    def publish(self, branch: str, bundle: str) -> str:
        """Push the branch from the bundle file at this path."""
        ...


class PullRequests(Protocol):
    def find_open(self, branch: str) -> PullRequest | None: ...

    def create(
        self, branch: str, title: str, body: str, is_draft: bool
    ) -> PullRequest: ...

    def update(self, pull: PullRequest, title: str, body: str) -> None: ...

    def mark_ready(self, pull: PullRequest) -> None: ...


class Media(Protocol):
    def add(self, path: str, content: bytes) -> str:
        """Add or replace a file, and return the commit that has it."""
        ...
