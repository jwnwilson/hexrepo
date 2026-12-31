"""What a sandbox asks to have published, and what comes back."""

from dataclasses import dataclass


class Refused(Exception):
    """Not done. Its text is shown to the agent, so it never holds a secret."""


@dataclass(frozen=True)
class PublishRequest:
    branch: str
    title: str
    body: str
    requested_by: str = ""
    is_ready: bool = False


@dataclass(frozen=True)
class MediaRequest:
    branch: str
    name: str


@dataclass(frozen=True)
class PullRequest:
    number: int
    node_id: str
    url: str
    is_draft: bool
