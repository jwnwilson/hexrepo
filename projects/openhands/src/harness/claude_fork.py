"""Gives each fork of a conversation its own Claude session.

OpenHands copies a conversation's messages, but leaves both copies on one Claude
session. So a fork would also remember what came after its starting point, and
the two would write to the same history. This copies the session as well, up to
the same message. Remove it once OpenHands does this itself.

OpenHands loads it into its own server: see infra/agent/canvas_ui_tool.py.
"""

import json
import logging
import re
import shutil
import subprocess
from collections.abc import Callable, Sequence
from functools import wraps
from pathlib import Path
from typing import Any

# The release this was tested with. It relies on parts that others may change
TESTED_VERSION = "1.73.1"
COPY_COMMAND = ("node", "/opt/harness/openhands/fork-session.mjs")
COPY_SECONDS = 20
NOTE = (
    "This conversation was forked from another one, which may still be working in"
    " the same folder. Before you change any file, make your own git worktree and"
    " work there."
)
HOOK_FEEDBACK = "[Stop hook feedback]"  # OpenHands sends these to Claude too
# OpenHands' own words, which Claude never said
FAILED_TURN = ("ACPerror:", "ACPprompttimedout", "(NoresponsefromACPserver)")
# Claude Code's own words, without spaces
NOT_PROMPTS = ("[Requestinterruptedbyuser", "<local-command-")
COMMAND = re.compile(
    r"<command-name>(.*?)</command-name>(?:.*?<command-args>(.*?)</command-args>)?"
)
# What a fork must not take over: whose session it is, and what is being sent
SESSION_STATE = {"acp_session_id", "acp_session_cwd"}
SENDING_STATE = {
    "acp_inflight_prompt_user_message_id",
    "acp_supersede_inflight_prompt",
}
SESSION_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")

Row = dict[str, Any]
Copy = Callable[[str, str], str]
Fork = Callable[..., Any]

logger = logging.getLogger(__name__)


class ForkFailed(Exception):
    """Why there is no fork, in words for the user."""


def _squeeze(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _blocks(row: Row) -> list[Row]:
    content = row["message"].get("content") or []
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def _text(row: Row) -> str:
    return _squeeze(
        "".join(b.get("text", "") for b in _blocks(row) if b.get("type") == "text")
    )


def _tools(row: Row, kind: str, key: str) -> set[str]:
    return {b[key] for b in _blocks(row) if b.get("type") == kind}


def _asked(row: Row) -> str:
    """A person's message as they typed it. Claude stores a command in parts."""
    text = _text(row)
    command = COMMAND.search(text)
    return command[1] + (command[2] or "") if command else text


def _is_prompt(row: Row) -> bool:
    """Whether a person sent it, and not Claude Code itself."""
    origin = (row.get("origin") or {}).get("kind", "human")
    return (
        row["type"] == "user"
        and origin == "human"
        and not row.get("isMeta")
        and not row.get("isCompactSummary")
        and not _tools(row, "tool_result", "tool_use_id")
        and not _text(row).startswith(NOT_PROMPTS)
    )


class _History:
    """Claude's own record of a conversation, without its helper agents."""

    def __init__(self, rows: list[Row]) -> None:
        self.rows = [
            row
            for row in rows
            if row.get("type") in {"user", "assistant"} and not row.get("isSidechain")
        ]
        self.prompts = [n for n, row in enumerate(self.rows) if _is_prompt(row)]
        self.used = self._positions("tool_use", "id")
        self.answered = self._positions("tool_result", "tool_use_id")

    def _positions(self, kind: str, key: str) -> dict[str, int]:
        return {t: n for n, row in enumerate(self.rows) for t in _tools(row, kind, key)}

    def prompt(self, text: str, after: int) -> int:
        for n in self.prompts:
            # OpenHands adds instructions after it
            if n > after and _asked(self.rows[n]).startswith(text):
                return n
        raise ForkFailed("Claude hasn't received one of these messages yet.")

    def next_prompt(self, after: int) -> int:
        """The next one that differs, because a failed turn is sent again."""
        text = _asked(self.rows[after]) if after >= 0 else None
        later = (n for n in self.prompts if n > after)
        return next((n for n in later if _asked(self.rows[n]) != text), len(self.rows))

    def ends_with(self, n: int, text: str) -> bool:
        """Whether the replies up to this row add up to the text.

        OpenHands sometimes shows several of Claude's messages as one.
        """
        joined = ""
        while n >= 0 and n not in self.prompts and len(joined) < len(text):
            if self.rows[n]["type"] == "assistant":
                joined = _text(self.rows[n]) + joined
            n -= 1
        return joined == text

    def reply(self, text: str, after: int, before: int) -> int | None:
        for n in range(after + 1, before):
            if _text(self.rows[n]) and self.ends_with(n, text):
                return n
        return None

    def cuts_a_step(self, last: int) -> bool:
        start = max((n for n in self.prompts if n <= last), default=-1)
        return any(
            start < n <= last and self.answered.get(tool, last + 1) > last
            for tool, n in self.used.items()
        )


def _said(event: Any) -> tuple[str, str] | None:
    """Who said what, for the events that are messages."""
    kind = type(event).__name__
    if kind == "ActionEvent" and event.tool_name == "finish":
        return "agent", _squeeze(event.action.message)
    if kind != "MessageEvent":
        return None
    text = "".join(getattr(c, "text", "") for c in event.llm_message.content)
    if event.source == "environment":
        return ("user", _squeeze(text)) if text.startswith(HOOK_FEEDBACK) else None
    return event.source, _squeeze(text)


def cut_point(events: Sequence[Any], rows: list[Row]) -> str | None:
    """The last message in Claude's history that belongs to these events."""
    history = _History(rows)
    asked = answered = -1
    # The end of a turn often repeats the message before it
    just_replied = False
    # A message that Claude doesn't have only matters if nothing comes after it
    missing = False
    for event in events:
        said = _said(event)
        if type(event).__name__ == "ACPToolCallEvent":
            tool = event.tool_call_id
            # Neither, if a helper agent used it
            position = history.answered.get(tool, history.used.get(tool, -1))
            answered, just_replied = max(answered, position), False
            missing = missing and position < 0
        elif said and said[0] == "user":
            asked = history.prompt(said[1], max(asked, answered))
            just_replied = missing = False
        elif said and said[1]:
            if just_replied and history.ends_with(answered, said[1]):
                continue
            found = history.reply(said[1], answered, history.next_prompt(asked))
            if found is not None:
                answered, just_replied, missing = found, True, False
            elif not said[1].startswith(FAILED_TURN):
                missing = True
    if missing:
        raise ForkFailed("Couldn't find this message in Claude's history.")
    last = max(asked, answered)
    if last < 0:
        return None
    if history.cuts_a_step(last):
        raise ForkFailed(
            "This point is in the middle of a step. Pick another message, or wait"
            " until the agent has finished."
        )
    return str(history.rows[last]["uuid"])


def copy_session(
    session: str,
    up_to: str,
    command: Sequence[str] = COPY_COMMAND,
    timeout: float = COPY_SECONDS,
) -> str:
    """Copies a Claude session up to a message, and returns the copy's ID."""
    try:
        done = subprocess.run(
            [*command, session, up_to],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        # Not its output, which could quote the conversation
        logger.error("Copying a Claude session failed: %s", type(error).__name__)
        raise ForkFailed("Couldn't copy Claude's memory. Try again.") from error
    made = done.stdout.strip()
    if not SESSION_ID.fullmatch(made) or made == session:
        logger.error("Copying a Claude session returned no new session")
        raise ForkFailed("Couldn't copy Claude's memory. Try again.")
    return made


def _session_file(home: Path, session: str) -> Path:
    if SESSION_ID.fullmatch(session):
        for file in home.glob(f"projects/*/{session}.jsonl"):
            return file
    raise ForkFailed("Claude's history of this conversation is gone.")


def _read_rows(file: Path) -> list[Row]:
    try:
        # Not splitlines, which also splits inside a message
        lines = file.read_text(encoding="utf-8").split("\n")
        return [json.loads(line) for line in lines if line]
    except (OSError, ValueError) as error:
        raise ForkFailed("Claude is still writing. Try again in a moment.") from error


def _session(conversation: Any) -> str | None:
    session = conversation._state.agent_state.get("acp_session_id")
    return session or getattr(conversation.agent, "acp_resume_session_id", None)


def _last_sent(events: Sequence[Any]) -> dict[str, str]:
    """Without this, OpenHands sends older messages of a shorter fork again."""
    sent = [e.id for e in events if (_said(e) or ("",))[0] == "user"]
    return {"acp_last_prompt_user_message_id": sent[-1]} if sent else {}


def _separate(
    made: Any,
    session: str | None,
    events: Sequence[Any],
    new_context: Callable[..., Any],
) -> None:
    """Moves a new fork to its own session, before its agent starts."""
    dropped = SENDING_STATE | (SESSION_STATE if session is None else set())
    kept = {k: v for k, v in made._state.agent_state.items() if k not in dropped}
    own = {} if session is None else {"acp_session_id": session, **_last_sent(events)}
    # Without this mark, the first message carries the instructions, and so the note
    made._state.agent_state = {**kept, **own, "acp_suffix_installed": False}

    context = made.agent.agent_context
    if context is None:
        context = new_context(current_datetime=None)
    suffix = context.system_message_suffix or ""
    if NOTE not in suffix:
        suffix = f"{suffix}\n\n{NOTE}".strip()
    made.agent = made._state.agent = made.agent.model_copy(
        update={
            "agent_context": context.model_copy(
                update={"system_message_suffix": suffix}
            ),
            "acp_resume_session_id": None,
        }
    )


def _discard(made: Any) -> None:
    """Removes a new fork, which would still use the original's session."""
    made.close()
    if made._state.persistence_dir:
        shutil.rmtree(made._state.persistence_dir, ignore_errors=True)


def wrap(fork: Fork, home: Path, copy: Copy, new_context: Callable[..., Any]) -> Fork:
    """OpenHands' fork, followed by a copy of the Claude session."""

    @wraps(fork)
    def separate_fork(
        self: Any, *, from_event_id: str | None = None, **options: Any
    ) -> Any:
        # An agent that is starting holds this, and then has a session
        with self._state:
            session = _session(self)
            if session is None:
                return fork(self, from_event_id=from_event_id, **options)
        if self.agent.acp_server != "claude-code":
            raise ForkFailed("Only conversations with Claude Code can be forked.")
        with self._state:
            # Fixed now, because the agent may be adding messages
            point = from_event_id or self._state.leaf_event_id
            if point not in self._state.events:
                raise ValueError(f"Unknown from_event_id: {point}")
            events = self._state.events.path_to_root(point)
        source = _session_file(home, session)
        up_to = cut_point(events, _read_rows(source))
        own = copy(session, up_to) if up_to else None
        try:
            made = fork(self, from_event_id=point, **options)
            try:
                _separate(made, own, events, new_context)
            except Exception:
                _discard(made)
                raise
        except Exception:
            if own:
                source.with_name(f"{own}.jsonl").unlink(missing_ok=True)
            raise
        return made

    return separate_fork


def guard(fork: Fork, original: Fork, version: str, refused: type[Exception]) -> Fork:
    """Refuses, in a way the page can show, rather than share a session."""

    @wraps(original)
    def guarded_fork(self: Any, **options: Any) -> Any:
        with self._state:
            if _session(self) is None:
                return original(self, **options)
        if version != TESTED_VERSION:
            raise refused("Forking is off until it is tested with this OpenHands.")
        try:
            return fork(self, **options)
        except ForkFailed as error:
            raise refused(str(error)) from error

    return guarded_fork
