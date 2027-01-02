"""Notion, OpenHands and GitHub together, for tests of whole passes."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from harness_helper.adaptor.files import FileStore
from harness_helper.domain.errors import BadRequest, Full, NotFound, Refused
from harness_helper.domain.interfaces import Agent
from harness_helper.domain.models import (
    NOT_OPEN,
    Checks,
    Comment,
    Notice,
    PullRequest,
    Status,
    Task,
    Tool,
)
from harness_helper.domain.task_runner import TaskRunner

NOW = datetime(2027, 1, 5, 9, 0, tzinfo=UTC)
PASS = timedelta(minutes=1)
TOOL = Tool("OpenHands", "https://agents.example.com/conversations", "/tasks")
LINK = "https://github.com/me/hexrepo/pull/9"
PULL = PullRequest(
    9,
    LINK,
    "sha-1",
    is_draft=False,
    is_merged=False,
    is_open=True,
    is_for_main=True,
    branch="agent/notion-p1",
)
# Made before the task, on a branch of its own
OTHER = replace(
    PULL, number=85, url=LINK[:-1] + "85", head="sha-85", branch="feat/webgl"
)


class Crash(Exception):
    """The server lost power."""


@dataclass
class World:
    """`fail` names the calls that break, and `fail_after` those that work first."""

    tasks_by_id: dict[str, Task] = field(default_factory=dict)
    text: str | None = "Change the footer."
    sessions: dict[str, str] = field(default_factory=dict)
    messages: list[str] = field(default_factory=list)
    received: list[tuple[str, str, datetime]] = field(default_factory=list)
    now: datetime = NOW
    is_full: bool = False
    has_room: bool = True  # Whether a sandbox is free
    sandbox_only: set[str] = field(default_factory=set)  # Projects
    can_read_names: bool = True
    bad_tasks: set[str] = field(default_factory=set)
    comments_on: set[str] = field(default_factory=lambda: {"p1"})
    comment_list: list[Comment] = field(default_factory=list)
    links: dict[str, str] = field(default_factory=dict)
    pull: PullRequest | None = None  # On the task's own branch
    other: PullRequest | None = None
    approved: bool = False
    reviews: dict[str, list[str]] = field(default_factory=dict)  # By commit
    check_result: Checks = Checks.PASSED
    merged: list[str] = field(default_factory=list)
    closed_pulls: list[int] = field(default_factory=list)
    refuses: set[Status] = field(default_factory=set)  # Notion has no such status
    stopped: list[str] = field(default_factory=list)
    started: list[tuple[str, str]] = field(default_factory=list)
    projects: list[str] = field(default_factory=list)  # Of what was started
    in_sandbox: list[str] = field(default_factory=list)  # Conversations
    shown_waiting: list[str] = field(default_factory=list)
    names_given: list[tuple[str, str]] = field(default_factory=list)
    notices: list[Notice] = field(default_factory=list)
    says: str = "Which footer?"
    failed_because: str = ""
    failed_at: datetime = NOW
    fail: dict[str, Exception] = field(default_factory=dict)
    fail_after: dict[str, Exception] = field(default_factory=dict)
    board_problems: tuple[str, ...] = ()

    # What the test does

    def add(self, page_id: str, status: Status = Status.TO_DO, **values: Any) -> None:
        task = Task(page_id, f"Task {page_id}", status, NOW - timedelta(days=1), None)
        self.tasks_by_id[page_id] = replace(task, **values)

    def set_status(self, page_id: str, status: Status) -> None:
        self.tasks_by_id[page_id] = replace(self.tasks_by_id[page_id], status=status)

    def status_of(self, page_id: str) -> str:
        return self.tasks_by_id[page_id].status

    def owner_says(self, text: str) -> None:
        self._add_comment(text, is_ours=False)

    def end_turn(self, status: str = "finished") -> None:
        self.sessions = dict.fromkeys(self.sessions, status)

    @property
    def our_comments(self) -> list[str]:
        return [comment.text for comment in self.comment_list if comment.is_ours]

    # Notion

    def tasks(self) -> tuple[Task, ...]:
        self._before("tasks")
        return tuple(
            task
            for task in self.tasks_by_id.values()
            if task.status not in NOT_OPEN and not task.is_archived
        )

    def closed(self) -> tuple[str, ...]:
        return tuple(
            page_id
            for page_id, task in self.tasks_by_id.items()
            if task.status == Status.CLOSED
        )

    def task(self, page_id: str) -> Task:
        self._before("task")
        return self.tasks_by_id[page_id]

    def read(self, page_id: str) -> str | None:
        self._check(f"{page_id} text")
        return self.text

    def comments(self, page_id: str) -> tuple[Comment, ...]:
        self._check(page_id)
        return tuple(self.comment_list) if page_id in self.comments_on else ()

    def has_closed(self) -> bool:
        return Status.CLOSED not in self.refuses

    def reads_names(self) -> bool:
        return self.can_read_names

    def names(self, comments: Iterable[Comment]) -> dict[str, str]:
        return {comment.id: "Ana" for comment in comments if not comment.is_ours}

    def update(
        self,
        page_id: str,
        status: Status,
        *,
        pull_request: str | None = None,
        conversation: str | None = None,
    ) -> None:
        self._before("update")
        if status in self.refuses:
            raise BadRequest("Notion answered 400")
        self.set_status(page_id, status)
        if conversation:
            conversation_id = conversation.rsplit("/", 1)[1]
            self.tasks_by_id[page_id] = replace(
                self.tasks_by_id[page_id], conversation_id=conversation_id
            )
        if pull_request:
            self.links[page_id] = pull_request
            self.tasks_by_id[page_id] = replace(
                self.tasks_by_id[page_id], pull_request=pull_request
            )
        self._after("update")

    def edit(self, page_id: str, *, pull_request: str) -> None:
        self._before("edit")
        self.links[page_id] = pull_request
        task = self.tasks_by_id[page_id]
        self.tasks_by_id[page_id] = replace(task, pull_request=pull_request)

    def comment(self, page_id: str, text: str) -> None:
        self._before("comment")
        self._add_comment(text, is_ours=True)

    def problems(self) -> tuple[str, ...]:
        return self.board_problems

    # OpenHands or Pi Roam

    def status(self, conversation_id: str) -> str | None:
        self._before("status")
        self._check(conversation_id)
        return self.sessions.get(conversation_id)

    def is_sandbox_only(self, project: str) -> bool:
        self._before("is_sandbox_only")
        return project in self.sandbox_only

    def has_free_sandbox(self) -> bool:
        self._before("has_free_sandbox")
        return self.has_room

    def show_waiting(self, tasks: Sequence[Task]) -> None:
        self._before("show_waiting")
        self.shown_waiting = [task.page_id for task in tasks]

    def release(self, conversation_id: str) -> None:
        self._before("release")
        if self.sessions.pop(conversation_id, None) is None:
            raise NotFound("No such session")
        self.in_sandbox.remove(conversation_id)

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
        self._before("start")
        if needs_sandbox:
            self.in_sandbox.append(conversation_id)
        assert conversation_id not in self.sessions
        self.started.append((folder, title))
        self.projects.append(project)
        self._receive(conversation_id, prompt)
        self._after("start")

    def send(self, conversation_id: str, text: str) -> None:
        self._before("send")
        assert self.sessions[conversation_id] != "running"
        self._receive(conversation_id, text, runs=not self.is_full)
        if self.is_full:
            raise Full("OpenHands answered 429")
        self._after("send")

    def resume(self, conversation_id: str) -> None:
        if self.is_full:
            raise Full("OpenHands answered 429")
        self.sessions[conversation_id] = "running"

    def has_message(self, conversation_id: str, text: str, since: datetime) -> bool:
        return any(
            (to, sent) == (conversation_id, text) and at >= since
            for to, sent, at in self.received
        )

    def stop(self, conversation_id: str) -> None:
        self._before("stop")
        self.sessions[conversation_id] = "paused"
        self.stopped.append(conversation_id)

    def rename(self, conversation_id: str, title: str) -> None:
        self._before("rename")
        if conversation_id not in self.sessions:
            raise NotFound("No such session")
        self.names_given.append((conversation_id, title))

    def notify(self, notice: Notice) -> None:
        self._before("notify")
        self.notices.append(notice)

    def last_message(self, conversation_id: str) -> str:
        self._before("last_message")
        return self.says

    def failure(self, conversation_id: str, since: datetime | None) -> str:
        self._before("failure")
        is_older = since is not None and self.failed_at < since
        return "" if is_older else self.failed_because

    # GitHub

    def repository(self) -> str:
        return "me/hexrepo"

    def latest(self, branch: str) -> PullRequest | None:
        self._before("latest")
        return self.pull

    def at(self, number: int) -> PullRequest | None:
        self._before("at")
        found = (pull for pull in (self.pull, self.other) if pull)
        return next((pull for pull in found if pull.number == number), None)

    def is_approved(self, pull: PullRequest) -> bool:
        return self.approved

    def open(self) -> tuple[PullRequest, ...]:
        self._before("open")
        return tuple(pull for pull in (self.pull, self.other) if pull and pull.is_open)

    def approvals(self, pull: PullRequest) -> tuple[str, ...]:
        return tuple(self.reviews.get(pull.head, ()))

    def checks(self, pull: PullRequest) -> Checks:
        return self.check_result

    def mark_ready(self, pull: PullRequest) -> None:
        self._before("mark_ready")
        self.pull = replace(pull, is_draft=False)

    def merge(self, pull: PullRequest) -> None:
        self._before("merge")
        assert not pull.is_merged
        assert not pull.is_draft
        self.merged.append(pull.head)
        merged = replace(pull, is_merged=True, is_open=False)
        if pull == self.other:
            self.other = merged
        else:
            self.pull = merged
        self._after("merge")

    def close(self, pull: PullRequest) -> None:
        self._before("close")
        assert pull == self.pull
        assert pull.is_open
        self.closed_pulls.append(pull.number)
        self.pull = replace(pull, is_open=False)

    def _receive(self, conversation_id: str, text: str, runs: bool = True) -> None:
        if runs:
            self.sessions[conversation_id] = "running"
        self.messages.append(text)
        self.received.append((conversation_id, text, self.now))

    def _check(self, name: str) -> None:
        if name in self.bad_tasks:
            raise Refused("Answered 422")

    def _add_comment(self, text: str, is_ours: bool) -> None:
        self.comment_list.append(Comment(str(len(self.comment_list)), text, is_ours))

    def _before(self, name: str) -> None:
        if name in self.fail:
            raise self.fail[name]

    def _after(self, name: str) -> None:
        if name in self.fail_after:
            raise self.fail_after[name]


@dataclass
class Service:
    """Each pass is a new process, so nothing is kept in memory."""

    world: World
    folder: Path
    now: datetime = NOW
    tool: Tool = TOOL
    agent: Agent | None = None

    def run(self, wait: timedelta = PASS) -> None:
        self.now += wait
        self.world.now = self.now
        services: Any = self.world
        agent = self.agent or self.world
        store = FileStore(self.folder)
        TaskRunner(services, agent, services, store, self.tool, self.now).run_pass()

    def finish_turn(self, status: str = "finished") -> None:
        self.world.end_turn(status)
        self.run()

    def switch(self, is_on: bool) -> None:
        if is_on:
            (self.folder / "on").touch()
        else:
            (self.folder / "on").unlink()
