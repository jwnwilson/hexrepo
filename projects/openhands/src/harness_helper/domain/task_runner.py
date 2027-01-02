"""One pass over the board. Nothing is kept in memory between passes."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import uuid4

from harness_helper.domain import prompts
from harness_helper.domain.closing import Closer, read_last_words
from harness_helper.domain.errors import NoSandbox, NotFound, PageGone, ServiceError
from harness_helper.domain.interfaces import Agent, PullRequests, Store, Tasks
from harness_helper.domain.merging import Merger
from harness_helper.domain.models import (
    NOT_OPEN,
    WAITING,
    Comment,
    Notice,
    PullRequest,
    Run,
    Status,
    Task,
    Tool,
)
from harness_helper.domain.pulls import is_link_to, pull_to_work_on
from harness_helper.domain.rules import (
    BLOCKED_REASONS,
    Step,
    branch_name,
    is_of_another_tool,
    is_settled,
    may_start,
    new_replies,
    next_step,
)
from harness_helper.domain.state import Record, State, digest
from harness_helper.domain.waiting import after_check, is_due, keep_waits

logger = logging.getLogger(__name__)
KEEP_NAMES = 500  # Also of tasks that left the board, because they can come back


@dataclass(frozen=True)
class TaskRunner:
    board: Tasks
    agent: Agent
    pull_requests: PullRequests
    store: Store
    tool: Tool
    now: datetime

    def run_pass(self) -> None:
        tasks = self.board.tasks()
        is_on = self.store.is_switched_on()
        # First, because what starts now no longer waits
        self._show_waiting(tasks if is_on else ())
        self._work(tasks, is_on)
        # Last, because the work matters more
        if is_on:
            self._name_conversations(tasks)

    def _work(self, tasks: Sequence[Task], is_on: bool) -> None:
        state = self._release_sandboxes(self.store.load(), tasks)
        waiting = tuple(task for task in tasks if task.status in WAITING)
        # A paused server leaves merging to the one that is on
        if is_on:
            state, waiting = self._settle_reviews(state, waiting)
            state = self._close_pulls(state, tasks)
            state = self._note_waits(state, waiting)
        if state.current:
            self._continue(state, state.current)
        elif (
            self._follow_owner(state, waiting)
            or not is_on
            or self._answer(state, waiting)
        ):
            return
        # New tasks first, because many checks can be due at once
        elif not (may_start(state.starts, self.now) and self._take_next(state, tasks)):
            self._check_again(state, waiting)

    def _name_conversations(self, tasks: Sequence[Task]) -> None:
        """Only when a task's ID or title changed, so that the owner can choose
        another name in the tool."""
        state = self.store.load()
        # The oldest task wins, because a copy in Notion can have the same link
        wanted = {task.conversation_id: task.name for task in reversed(tasks)}
        names = state.names
        for conversation, name in wanted.items():
            if conversation is None or names.get(conversation) == name:
                continue
            try:
                self.agent.rename(conversation, name)
            except NotFound:
                logger.info("There is no session %s to name", conversation)
            except ServiceError as error:
                logger.warning("Could not name a conversation. %s", error)
                continue  # The next pass tries again
            names = {**names, conversation: name}
        if names != state.names:
            kept = dict(list(names.items())[-KEEP_NAMES:])
            self.store.save(replace(state, names=kept))

    # Sandboxes

    def _release_sandboxes(self, state: State, tasks: Sequence[Task]) -> State:
        """Ends the conversations whose tasks are done with their sandbox."""
        known = {task.page_id: task for task in tasks}
        current = state.current.conversation_id if state.current else None
        for conversation, page_id in state.sandboxes.items():
            if conversation == current:
                continue
            try:
                if self._still_needs(conversation, page_id, known):
                    continue
                self.agent.release(conversation)
            except NotFound:
                logger.info("Session %s is gone already", conversation)
            except ServiceError as error:
                logger.warning("Could not give a sandbox back. %s", error)
                continue  # The next pass tries again
            state = state.release(conversation)
            self.store.save(state)
        return state

    def _still_needs(
        self, conversation: str, page_id: str, known: Mapping[str, Task]
    ) -> bool:
        try:
            # Those that are done aren't among the known ones
            task = known.get(page_id) or self.board.task(page_id)
        except PageGone:
            return False
        is_open = task.status not in (*NOT_OPEN, Status.TO_DO) and not task.is_archived
        return is_open and task.conversation_id == conversation

    def _has_free_sandbox(self) -> bool | None:
        """None if nobody can tell, which must not hold up other tasks."""
        try:
            return self.agent.has_free_sandbox()
        except ServiceError as error:
            logger.warning("Could not check the sandboxes. %s", error)
            return None

    def _is_sandbox_only(self, task: Task) -> bool | None:
        """None if nobody can tell, which must not start it on the server."""
        try:
            return self.agent.is_sandbox_only(self._project(task.project))
        except ServiceError as error:
            logger.warning("Could not check a task's project. %s", error)
            return None

    def _project(self, chosen: str) -> str:
        """Where its session goes, or empty if the tool has no projects."""
        default = self.tool.default_project
        return "" if default is None else chosen or default

    def _show_waiting(self, tasks: Sequence[Task]) -> None:
        """Also while another task is worked on. If nobody can tell which ones wait,
        the owner keeps seeing those of the last pass."""
        needs = {
            task: task.needs_sandbox or self._is_sandbox_only(task)
            for task in self._ready(tasks)
        }
        waiting = tuple(task for task, is_needed in needs.items() if is_needed)
        has_room = self._has_free_sandbox() if waiting else True
        if has_room is None or None in needs.values():
            return
        try:
            self.agent.show_waiting(() if has_room else waiting)
        except ServiceError as error:
            logger.warning("Could not show which tasks wait. %s", error)

    def _say_no_room(self, task: Task, reason: str) -> None:
        """Once, for as long as it waits."""
        try:
            comments = self.board.comments(task.page_id)
        except ServiceError as error:
            logger.warning("Could not read a task's comments. %s", error)
            return
        ours = [comment.text for comment in comments if comment.is_ours]
        if ours[-1:] != [reason]:
            self._say(task.page_id, reason)

    # Tasks waiting for the owner

    def _settle_reviews(
        self, state: State, waiting: Sequence[Task]
    ) -> tuple[State, tuple[Task, ...]]:
        """Merges what was approved. Returns the tasks that still wait."""
        merger = Merger(self.board, self.pull_requests)
        kept: tuple[Task, ...] = ()
        for task in waiting:
            if task.status == Status.IN_REVIEW and self._is_done(merger, task):
                state = state.forget(task.page_id)
                self.store.save(state)
            else:
                kept = (*kept, task)
        return state, kept

    def _close_pulls(self, state: State, tasks: Sequence[Task]) -> State:
        """Of tasks that were closed, by the agent or the owner."""
        on_board = {task.page_id for task in tasks}
        current = {state.current.page_id} if state.current else set()
        known = state.records.keys() - on_board - current
        for page_id in Closer(self.board, self.pull_requests).close_pulls(known):
            state = state.forget(page_id)
            self.store.save(state)
        return state

    def _is_done(self, merger: Merger, task: Task) -> bool:
        try:
            status = merger.settle(task)
        except ServiceError as error:
            logger.warning("Could not check a pull request. %s", error)
            return False
        if status is Status.BLOCKED:
            self._notify(task.page_id, prompts.SEE_TASK)
        return status is Status.DONE

    def _follow_owner(self, state: State, waiting: Sequence[Task]) -> bool:
        """The owner can also carry on a conversation in the tool itself."""
        for task in waiting:
            conversation = task.conversation_id
            if conversation and self._is_running(conversation):
                run = Run(
                    task.page_id,
                    task.title,
                    conversation,
                    self.now,
                    is_launched=True,
                    is_reply=True,
                )
                self.store.save(state.start(run, state.records.get(task.page_id)))
                self.board.update(task.page_id, Status.IN_PROGRESS)
                return True
        return False

    def _is_running(self, conversation_id: str) -> bool:
        try:
            return self.agent.status(conversation_id) == "running"
        except ServiceError as error:
            logger.warning("Could not check a conversation. %s", error)
            return False

    def _answer(self, state: State, waiting: Sequence[Task]) -> bool:
        for task in waiting:
            known = state.records.get(task.page_id)
            conversation = task.conversation_id
            try:
                comments = self.board.comments(task.page_id)
                replies = new_replies(
                    comments,
                    known.seen if known else None,
                    is_in_review=task.status == Status.IN_REVIEW,
                )
                if not replies:
                    continue
                text = self.board.read(task.page_id)
                pull = self._other_pull(task)
                if conversation and self.agent.status(conversation) is None:
                    conversation = None
            except ServiceError as error:
                logger.warning("Could not read a task's replies. %s", error)
                continue
            self._reply(state, task, comments, replies, text, conversation, pull)
            return True
        return False

    def _reply(
        self,
        state: State,
        task: Task,
        comments: Sequence[Comment],
        replies: Sequence[Comment],
        text: str | None,
        conversation: str | None,
        pull: PullRequest | None,
    ) -> None:
        known = state.records.get(task.page_id)
        old = known.digest if known else ""
        new = digest(task.title, text) if text else old
        record = Record(tuple(comment.id for comment in comments), new)
        if is_of_another_tool(task, self.tool.name):
            # That one answers if it can see the task, so its status is left alone
            self._say(task.page_id, prompts.elsewhere(self.tool.name))
            self.store.save(state.remember(task.page_id, record))
            return
        if not conversation:
            self.board.update(task.page_id, Status.BLOCKED)
            self._say(task.page_id, prompts.GONE)
            self._notify(task.page_id, prompts.GONE)
            self.store.save(state.remember(task.page_id, record))
            return
        changed = (task.title, text) if text and known and new != old else None
        message = prompts.reply_message(self._said(replies), changed, pull)
        run = Run(
            task.page_id,
            task.title,
            conversation,
            self.now,
            is_launched=False,
            message=message,
            is_reply=True,
        )
        # Saved first, so a crash from here on continues this turn
        started = state.start(run, record)
        self.store.save(started)
        self._launch(started, run)

    def _said(self, comments: Sequence[Comment]) -> tuple[prompts.Said, ...]:
        """What people wrote, with their names."""
        names = self.board.names(comments)
        return tuple(
            (names[comment.id], comment.text)
            for comment in comments
            if not comment.is_ours
        )

    # Tasks that nobody answers

    def _note_waits(self, state: State, waiting: Sequence[Task]) -> State:
        current = state.current.page_id if state.current else None
        pages = (task.page_id for task in waiting)
        waits = keep_waits(state.waits, pages, current, self.now)
        if waits == state.waits:
            return state
        noted = replace(state, waits=waits)
        self.store.save(noted)
        return noted

    def _check_again(self, state: State, waiting: Sequence[Task]) -> None:
        """Starts a turn for one task that has waited for long."""
        for task in waiting:
            wait = state.waits.get(task.page_id)
            conversation = task.conversation_id
            if not conversation or is_of_another_tool(task, self.tool.name):
                continue
            if wait is None or not is_due(wait, self.now):
                continue
            try:
                seen = self._seen_if_unanswered(state, task)
                is_there = self.agent.status(conversation) is not None
            except ServiceError as error:
                logger.warning("Could not check a waiting task. %s", error)
                continue
            if seen is None:
                continue
            state = state.keep_wait(task.page_id, after_check(wait, self.now))
            if is_there:
                record = state.records.get(task.page_id) or Record(seen, "")
                self._check(state, task, conversation, record)
                return
            self.store.save(state)
            self._say(task.page_id, prompts.REMINDER)
            self._notify(task.page_id, prompts.REMINDER, is_check=True)

    def _seen_if_unanswered(self, state: State, task: Task) -> tuple[str, ...] | None:
        """Its comments, or None if there is an answer, which couldn't be sent yet."""
        known = state.records.get(task.page_id)
        comments = self.board.comments(task.page_id)
        is_in_review = task.status == Status.IN_REVIEW
        seen = known.seen if known else None
        if new_replies(comments, seen, is_in_review=is_in_review):
            return None
        return tuple(comment.id for comment in comments)

    def _check(
        self, state: State, task: Task, conversation: str, record: Record
    ) -> None:
        run = Run(
            task.page_id,
            task.title,
            conversation,
            self.now,
            is_launched=False,
            message=prompts.CHECK,
            is_reply=True,
            is_check=True,
        )
        started = state.start(run, record)
        self.store.save(started)
        self._launch(started, run)

    # New tasks

    def _take_next(self, state: State, tasks: Sequence[Task]) -> bool:
        """Whether there was one."""
        task = self._next_ready(tasks)
        if task is None:
            return False
        text = self.board.read(task.page_id)
        if not text:
            reason = prompts.CANNOT_READ if text is None else prompts.EMPTY
            self.board.update(task.page_id, Status.BLOCKED)
            self._say(task.page_id, reason, prompts.START_AGAIN)
            self._notify(task.page_id, prompts.notice_text(reason, prompts.START_AGAIN))
            return True
        comments = self.board.comments(task.page_id)
        message = prompts.first_message(
            task.title,
            text,
            self._said(comments),
            self._branch(task),
            self.pull_requests.repository(),
            "" if self.tool.default_project is None else task.project,
            needs_sandbox=task.needs_sandbox,
        )
        run = Run(
            task.page_id,
            task.name,
            str(uuid4()),
            self.now,
            is_launched=False,
            message=message,
            project=task.project,
            needs_sandbox=task.needs_sandbox,
        )
        seen = tuple(comment.id for comment in comments)
        started = state.start(run, Record(seen, digest(task.title, text)))
        self.store.save(started)
        self._launch(started, run)
        return True

    def _ready(self, tasks: Sequence[Task]) -> tuple[Task, ...]:
        return tuple(
            task
            for task in tasks
            if task.status == Status.TO_DO and is_settled(task, self.now)
        )

    def _next_ready(self, tasks: Sequence[Task]) -> Task | None:
        for task in self._ready(tasks):
            is_sandbox_only = self._is_sandbox_only(task)
            if is_sandbox_only is None:
                continue
            if not (is_sandbox_only or task.needs_sandbox):
                return task
            has_room = self._has_free_sandbox()
            if has_room:
                return replace(task, needs_sandbox=True)
            if has_room is False:
                reason = (
                    prompts.NO_ROOM_IN_PROJECT if is_sandbox_only else prompts.NO_ROOM
                )
                self._say_no_room(task, reason)
        return None

    def _branch(self, task: Task) -> str:
        pull = self._other_pull(task)
        return pull.branch if pull else branch_name(task.page_id)

    def _other_pull(self, task: Task) -> PullRequest | None:
        """The one that the owner linked, if it isn't the task's own."""
        # Without a link, work starts even if GitHub is down
        if not task.pull_request:
            return None
        pull = pull_to_work_on(self.pull_requests, task.page_id, task.pull_request)
        is_own = pull is None or pull.branch == branch_name(task.page_id)
        return None if is_own else pull

    # The current turn

    def _launch(self, state: State, run: Run) -> None:
        # In a check, the task still waits: the owner can approve it, and it is merged
        if not run.is_check:
            link = self._link(run)
            self.board.update(run.page_id, Status.IN_PROGRESS, conversation=link)
        try:
            self._start_or_send(run)
        except NoSandbox:
            logger.info("Session %s has to wait for a sandbox", run.conversation_id)
            self.board.update(run.page_id, Status.TO_DO)
            self.store.save(state.undo_start())
            return
        self.store.save(state.mark_launched(self.now))
        logger.info("Started a turn in session %s", run.conversation_id)

    def _start_or_send(self, run: Run) -> None:
        if run.is_reply:
            self._send(run)
        else:
            page = branch_name(run.page_id).rsplit("-", 1)[1]
            folder = f"{self.tool.work_folder}/{page}"
            self.agent.start(
                run.conversation_id,
                folder,
                run.message,
                run.title,
                self._project(run.project),
                needs_sandbox=run.needs_sandbox,
            )

    def _send(self, run: Run) -> None:
        if self._was_sent(run):
            # The tool saved it, but was too full to run it
            self.agent.resume(run.conversation_id)
        else:
            self.agent.send(run.conversation_id, run.message)

    def _was_sent(self, run: Run) -> bool:
        return self.agent.has_message(run.conversation_id, run.message, run.started_at)

    def _continue(self, state: State, run: Run) -> None:
        status = self.agent.status(run.conversation_id)
        task = self._current_task(run)
        if task is None:
            if status is not None:
                self.agent.stop(run.conversation_id)
            logger.info("Session %s was dropped by the owner", run.conversation_id)
            self.store.save(state.finish())
            return
        if not run.is_launched and self._has_arrived(run, status):
            self.store.save(state.mark_launched(self.now))
            return
        if run.is_launched:
            self._link_pull(task)
        decision = next_step(run, status, self.now, self.tool.name)
        match decision.step:
            case Step.WAIT:
                return
            case Step.LAUNCH:
                self._launch(state, run)
                return
            case Step.DELIVER:
                self._deliver(run)
            case Step.STOP:
                self.agent.stop(run.conversation_id)
                self._fail(run, decision.reason)
            case Step.BLOCK if decision.reason == BLOCKED_REASONS["error"]:
                self._fail(run, prompts.failed(self._failure(run)), has_failed=True)
            case Step.BLOCK:
                self._fail(run, decision.reason)
        self.store.save(state.finish())

    def _current_task(self, run: Run) -> Task | None:
        """None if the owner dropped it."""
        try:
            task = self.board.task(run.page_id)
        except PageGone:
            return None
        # Before the launch, a new task is still To Do
        is_restarted = task.status == Status.TO_DO and (run.is_launched or run.is_reply)
        return None if task.status in NOT_OPEN or is_restarted else task

    def _link_pull(self, task: Task) -> None:
        """As soon as the agent opened it, also as a draft, so that the owner finds it
        even if the agent stops with a question. The agent doesn't have to remember."""
        try:
            pull = pull_to_work_on(self.pull_requests, task.page_id, task.pull_request)
            if pull and pull.is_open and not is_link_to(task.pull_request, pull):
                self.board.edit(task.page_id, pull_request=pull.url)
        except ServiceError as error:
            logger.warning("Could not link the pull request. %s", error)

    def _has_arrived(self, run: Run, status: str | None) -> bool:
        """Whether a turn that was never marked as launched is running after all."""
        if not run.is_reply:
            return status is not None
        return status == "running" and self._was_sent(run)

    def _deliver(self, run: Run) -> None:
        link = self.board.task(run.page_id).pull_request
        message, is_dropped = self._last_words(run)
        # In a check, nobody asked for that
        if is_dropped and run.is_reply and not run.is_check:
            closer = Closer(self.board, self.pull_requests)
            status, outcome = closer.close(run.page_id, link)
            self._say(run.page_id, message, outcome)
            logger.info("Session %s ended as %s", run.conversation_id, status)
            return
        pull = pull_to_work_on(self.pull_requests, run.page_id, link)
        if pull is None or not pull.is_open or pull.is_draft:
            # The owner has to agree first
            self._block(run, prompts.WANTS_TO_CLOSE if is_dropped else "")
            return
        self.board.update(run.page_id, Status.IN_REVIEW, pull_request=pull.url)
        approves = self.tool.merges_approved
        how = prompts.HOW_TO_APPROVE if approves else prompts.HOW_TO_MERGE
        self._say(run.page_id, message, how)
        text = prompts.notice_text(message)
        self._notify(run.page_id, text, is_check=run.is_check)
        logger.info("Session %s finished %s", run.conversation_id, pull.url)

    def _fail(self, run: Run, reason: str, has_failed: bool = False) -> None:
        self._block(run, reason, has_failed, is_kept=run.is_check)

    def _block(
        self,
        run: Run,
        reason: str = "",
        has_failed: bool = False,
        is_kept: bool = False,
    ) -> None:
        if not is_kept:
            self.board.update(run.page_id, Status.BLOCKED)
        logger.info("Session %s needs the owner. %s", run.conversation_id, reason)
        message, _ = self._last_words(run)
        # It may be about the same error
        shown = prompts.without_secrets(message) if has_failed else message
        self._say(run.page_id, reason, shown, prompts.REPLY_HERE)
        text = prompts.notice_text(reason, shown)
        self._notify(run.page_id, text, is_check=run.is_check)

    def _link(self, run: Run) -> str:
        return f"{self.tool.conversation_url}/{run.conversation_id}"

    def _last_words(self, run: Run) -> tuple[str, bool]:
        """What to post, and whether the agent said that the task is dropped."""
        try:
            message = self.agent.last_message(run.conversation_id)
        except NotFound:
            return "", False
        except ServiceError as error:
            logger.warning("Could not read the last message. %s", error)
            return "", False
        text, is_dropped = read_last_words(message)
        comment = prompts.agent_comment(text, self._link(run), self.tool.name)
        return comment, is_dropped

    def _failure(self, run: Run) -> str:
        # A new conversation can fail before the pass that marks it as launched
        since = run.started_at if run.is_reply else None
        try:
            return self.agent.failure(run.conversation_id, since)
        except ServiceError as error:
            logger.warning("Could not read why the agent stopped. %s", error)
            return ""

    def _notify(self, page_id: str, text: str, *, is_check: bool = False) -> None:
        """Tells the owners that the task waits for them. Extra to the comment on the
        task, so a failure only means no message."""
        try:
            task = self.board.task(page_id)
            if task.status not in WAITING:
                return
            title = prompts.notice_title(task.name, task.status, is_check=is_check)
            self.agent.notify(
                Notice(
                    conversation_id=task.conversation_id or "",
                    title=title,
                    text=text,
                    owners=task.owners,
                    task=task.link,
                    pull_request=task.pull_request,
                )
            )
        except ServiceError as error:
            logger.warning("Could not tell the owner of a task. %s", error)

    def _say(self, page_id: str, *parts: str) -> None:
        """The status is already set, so a failure here must not hold up the rest."""
        text = "\n\n".join(part for part in parts if part)
        if not text:
            return
        try:
            self.board.comment(page_id, text)
        except ServiceError as error:
            logger.warning("Could not comment on the task. %s", error)
