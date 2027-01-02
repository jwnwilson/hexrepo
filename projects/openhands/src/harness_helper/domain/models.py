"""Tasks, their pages and comments, and pull requests."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum, StrEnum, auto

# Notion refuses more than 2000. The rest is for the number, and for emoji, which
# may count double
MAX_TEXT = 1900
MAX_NAME = 200  # OpenHands and Pi Roam refuse more
UNTITLED = "Untitled task"
SOMEONE = "Someone"  # If Notion doesn't give the name
OWNER = "Owner"  # Signs on a task board that nobody else can use

OPENHANDS = "OpenHands"
PI_ROAM = "Pi Roam"
# In the links to each tool's conversations, before the ID
CONVERSATION_PATHS = {
    OPENHANDS: "/conversations",
    PI_ROAM: "/x/hexrepo.agent-tasks/session",
}


class Status(StrEnum):
    BACKLOG = "Backlog"
    TO_DO = "To Do"
    IN_PROGRESS = "In Progress"
    BLOCKED = "Blocked"
    IN_REVIEW = "In Review"
    DONE = "Done"
    CLOSED = "Closed"  # Won't be done


NOT_OPEN = (Status.BACKLOG, Status.DONE, Status.CLOSED)  # No agent works on them
WAITING = (Status.BLOCKED, Status.IN_REVIEW)  # For the owner


@dataclass(frozen=True)
class Task:
    page_id: str
    title: str
    status: str
    edited_at: datetime
    conversation_id: str | None
    task_id: str = ""  # Such as HEX-7, if the board has a column for it
    pull_request: str | None = None  # The link, which may be to anything
    conversation: str | None = None  # The same
    project: str = ""
    needs_sandbox: bool = False
    is_archived: bool = False
    owners: tuple[str, ...] = ()  # Names. Empty if nobody is chosen
    link: str | None = None

    @property
    def name(self) -> str:
        """For its conversation."""
        parts = (self.task_id, " ".join(self.title.split()))
        return " - ".join(filter(None, parts))[:MAX_NAME] or UNTITLED


@dataclass(frozen=True)
class Comment:
    id: str
    text: str
    is_ours: bool
    user_id: str = ""
    # The name that a connection gave: who wrote it on a task board, or the approver
    signed: str = ""


@dataclass(frozen=True)
class Run:
    """One turn of the agent. Saved before anything starts."""

    page_id: str
    title: str
    conversation_id: str
    started_at: datetime
    is_launched: bool
    message: str = ""
    is_reply: bool = False
    project: str = ""  # As in Notion
    needs_sandbox: bool = False
    is_check: bool = False  # Nobody answered, so the agent looks again. Also a reply


@dataclass(frozen=True)
class Notice:
    """A message to the owners of a task."""

    conversation_id: str  # Empty if there is none
    title: str
    text: str
    owners: tuple[str, ...]
    task: str | None  # Links
    pull_request: str | None


@dataclass(frozen=True)
class Value:
    text: str
    link: str | None = None
    is_tag: bool = False


@dataclass(frozen=True)
class Attribute:
    name: str
    values: tuple[Value, ...]  # Empty if the column is


@dataclass(frozen=True)
class Page:
    """A task as its owner sees it. Links are None unless they are safe to open."""

    page_id: str
    title: str
    status: str
    edited_at: datetime
    pull_request: str | None
    conversation: str | None
    link: str | None
    is_archived: bool | None  # None if the board has no column for it
    tags: tuple[str, ...]
    attributes: tuple[Attribute, ...]
    task_id: str
    project: str = ""


@dataclass(frozen=True)
class View:
    name: str
    link: str | None


@dataclass(frozen=True)
class Part:
    text: str
    link: str | None


@dataclass(frozen=True)
class Message:
    id: str
    is_ours: bool
    author: str
    written_at: datetime
    parts: tuple[Part, ...]
    markdown: str


@dataclass(frozen=True)
class PullRequest:
    number: int
    url: str
    head: str
    is_draft: bool
    is_merged: bool
    is_open: bool
    is_for_main: bool
    branch: str
    title: str = ""


@dataclass(frozen=True)
class Offer:
    """Whether a pull request can be approved, and which commit."""

    is_open: bool
    hint: str = ""
    commit: str | None = None


@dataclass(frozen=True)
class PullOffer:
    """The same, for one that was asked for by its number."""

    number: int
    title: str
    url: str
    offer: Offer


class Checks(Enum):
    PASSED = auto()
    RUNNING = auto()
    FAILED = auto()


@dataclass(frozen=True)
class Tool:
    name: str
    conversation_url: str  # Without the slash and ID at the end
    work_folder: str
    # For tasks without one. None if the tool has no projects
    default_project: str | None = None
    # Or the owner merges each pull request on GitHub
    merges_approved: bool = True


# The link on the task, then the pull request and its latest commit
Version = tuple[str | None, str | None, str | None]


@dataclass(frozen=True)
class Look:
    """What is known about a task since it went to In Review."""

    # None once it changed, because the owner may have read what was there before.
    # That lasts until they were told to look again
    version: Version | None
    comments: frozenset[str]
    link: str | None = None  # On the task, when the owner could last read it
    is_away: bool = False  # Whether the task left In Review since
