"""What the rules need from the outside. The adaptors provide it."""

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import Protocol

from harness_helper.domain.models import (
    Checks,
    Comment,
    Look,
    Message,
    Notice,
    Offer,
    Page,
    PullOffer,
    PullRequest,
    Status,
    Task,
    View,
)
from harness_helper.domain.state import State


class Agent(Protocol):
    """A tool that runs agents, such as OpenHands."""

    def status(self, conversation_id: str) -> str | None:
        """In OpenHands' words, or None if there is no such session."""

    def is_sandbox_only(self, project: str) -> bool:
        """Whether sessions in this project can't run on the server itself, as in one
        that is shared with friends."""

    def has_free_sandbox(self) -> bool:
        """Whether a task that needs a sandbox can start now."""

    def show_waiting(self, tasks: Sequence[Task]) -> None:
        """Shows the owner which tasks wait for a sandbox, instead of those before."""

    def start(
        self,
        conversation_id: str,
        folder: str,
        prompt: str,
        title: str,
        project: str,
        *,
        needs_sandbox: bool = False,
    ) -> None:
        """`project` is empty if the tool has none."""

    def release(self, conversation_id: str) -> None:
        """Ends a conversation that is done with its sandbox."""

    def send(self, conversation_id: str, text: str) -> None: ...

    def resume(self, conversation_id: str) -> None:
        """Runs the agent on messages that were saved but not answered."""

    def has_message(self, conversation_id: str, text: str, since: datetime) -> bool: ...

    def stop(self, conversation_id: str) -> None: ...

    def rename(self, conversation_id: str, title: str) -> None: ...

    def notify(self, notice: Notice) -> None:
        """Puts a message in the owners' inbox, if the tool has one."""

    def last_message(self, conversation_id: str) -> str: ...

    def failure(self, conversation_id: str, since: datetime | None) -> str:
        """Why the latest turn failed, or empty if nothing says so. `since` is when it
        began, or None if it is the only one."""


class Tasks(Protocol):
    """The tasks in the chosen view, for the service that runs them."""

    def tasks(self) -> tuple[Task, ...]: ...

    def closed(self) -> tuple[str, ...]:
        """The IDs of those that were set to Closed lately, in any view."""

    def task(self, page_id: str) -> Task: ...

    def read(self, page_id: str) -> str | None:
        """The whole text, or None if only part of it can be read."""

    def comments(self, page_id: str) -> tuple[Comment, ...]: ...

    def names(self, comments: Iterable[Comment]) -> dict[str, str]:
        """Who wrote each comment that isn't ours, by the comment's ID."""

    def update(
        self,
        page_id: str,
        status: Status,
        *,
        pull_request: str | None = None,
        conversation: str | None = None,
    ) -> None: ...

    def edit(self, page_id: str, *, pull_request: str) -> None: ...

    def comment(self, page_id: str, text: str) -> None: ...


class Pages(Protocol):
    """The same tasks as their owner sees them, for the task board's page."""

    @property
    def view(self) -> View: ...

    def offers(self, view_id: str) -> bool:
        """Whether tasks can come from this view instead."""

    def pages(self, *, with_closed: bool = False) -> tuple[Page, ...]: ...

    def archived(self) -> tuple[Page, ...]: ...

    def page(self, page_id: str) -> Page: ...

    def read(self, page_id: str) -> str | None: ...

    def messages(self, page_id: str) -> tuple[Message, ...]: ...

    def edit(
        self,
        page_id: str,
        *,
        title: str | None = None,
        status: Status | None = None,
        pull_request: str | None = None,
    ) -> None:
        """Changes what isn't None. An empty `pull_request` removes the link."""

    def replace_text(self, page_id: str, text: str) -> None: ...

    def set_archived(self, page_id: str, is_archived: bool) -> None: ...

    def name_of_email(self, email: str) -> str: ...

    def reply_from_board(self, page_id: str, text: str, author: str) -> None: ...


class Reviews(Protocol):
    """The tasks that wait for an approval, in any view."""

    def in_review(self) -> tuple[Page, ...]: ...

    def comments(self, page_id: str) -> tuple[Comment, ...]: ...

    def name_of_user(self, user_id: str) -> str | None:
        """None if it may not be read. An error if it can't be right now."""

    def comment_as(self, page_id: str, text: str, author: str) -> None: ...


class DeskBoard(Protocol):
    """One task, in any view, for approving it at once."""

    def any_page(self, page_id: str) -> Page: ...

    def active(self) -> tuple[Page, ...]:
        """What an agent works on or will, or what waits for the owner."""

    def email_of_user(self, user_id: str) -> str | None:
        """In small letters. None if it may not be read. An error if it can't be right
        now."""

    def update(
        self, page_id: str, status: Status, *, pull_request: str | None = None
    ) -> None: ...

    def comment_as(self, page_id: str, text: str, author: str) -> None: ...


class Desk(Protocol):
    """Where a task board gets approvals."""

    def look(self, page_id: str) -> Offer: ...

    def approve(self, page_id: str, commit: str, email: str | None) -> None:
        """Raises NotApproved with the reason."""

    def pulls(self) -> tuple[PullOffer, ...]:
        """The open pull requests that no task is about."""

    def look_at(self, number: int) -> PullOffer:
        """Any pull request. Raises NotApproved if there is none."""

    def approve_pull(self, number: int, commit: str, email: str | None) -> PullOffer:
        """Raises NotApproved with the reason."""


class PullRequests(Protocol):
    def repository(self) -> str:
        """With its owner, such as me/hexrepo."""

    def latest(self, branch: str) -> PullRequest | None:
        """The newest one, open or not."""

    def at(self, number: int) -> PullRequest | None:
        """The one with this number, unless it comes from a fork."""

    def open(self) -> tuple[PullRequest, ...]:
        """All that are open, unless they come from a fork."""

    def is_approved(self, pull: PullRequest) -> bool:
        """Whether the owner's last word was to approve exactly this commit."""

    def approvals(self, pull: PullRequest) -> tuple[str, ...]:
        """What each approval of this commit says that nothing took back since."""

    def checks(self, pull: PullRequest) -> Checks: ...

    def mark_ready(self, pull: PullRequest) -> None:
        """No longer a draft."""

    def merge(self, pull: PullRequest) -> None: ...

    def close(self, pull: PullRequest) -> None:
        """Without merging it."""


class Approver(Protocol):
    def approve(self, pull: PullRequest, reason: str) -> None:
        """Approves only the commit in `pull`."""


class Progress(Protocol):
    """What the task board may know about the service that runs tasks."""

    def is_switched_on(self) -> bool: ...

    def load(self) -> State: ...


class DefaultProject(Protocol):
    """The project of tasks that have none in Notion."""

    def default(self) -> str: ...

    def save(self, name: str) -> None: ...


class Store(Progress, Protocol):
    """What the service that runs tasks remembers between passes."""

    def save(self, state: State) -> None: ...


class LookStore(Protocol):
    """The same, for approvals."""

    def load(self) -> Mapping[str, Look]: ...

    def save(self, looks: Mapping[str, Look]) -> None: ...
