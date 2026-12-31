"""Forks made-up conversations, with stand-ins for OpenHands and for Claude's copy."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from harness.claude_fork import (
    NOTE,
    TESTED_VERSION,
    ForkFailed,
    copy_session,
    cut_point,
    guard,
    wrap,
)

SESSION = "11111111-1111-4111-8111-111111111111"
COPY = "22222222-2222-4222-8222-222222222222"
Row = dict[str, Any]


# Claude's own history. Each row's uuid is its position


def said(role: str, *blocks: Row, **extra: Any) -> Row:
    return {"type": role, "message": {"role": role, "content": list(blocks)}, **extra}


def text(value: str) -> Row:
    return {"type": "text", "text": value}


def uses(tool: str) -> Row:
    return said("assistant", {"type": "tool_use", "id": tool, "name": "Bash"})


def result(tool: str) -> Row:
    return said("user", {"type": "tool_result", "tool_use_id": tool, "content": "x"})


def user(value: str) -> Row:
    return said("user", text(value))


def agent(value: str) -> Row:
    return said("assistant", text(value))


def numbered(*rows: Row) -> list[Row]:
    return [{**row, "uuid": f"row-{n}"} for n, row in enumerate(rows)]


# OpenHands' events. Only the names of their classes and these fields are used


class MessageEvent(SimpleNamespace): ...


class ActionEvent(SimpleNamespace): ...


class ACPToolCallEvent(SimpleNamespace): ...


class ConversationStateUpdateEvent(SimpleNamespace): ...


def message(source: str, value: str) -> MessageEvent:
    content = [SimpleNamespace(text=value)]
    return MessageEvent(source=source, llm_message=SimpleNamespace(content=content))


def finish(value: str) -> ActionEvent:
    return ActionEvent(tool_name="finish", action=SimpleNamespace(message=value))


def tool(call: str) -> ACPToolCallEvent:
    return ACPToolCallEvent(tool_call_id=call)


NOISE = ConversationStateUpdateEvent()

HISTORY = numbered(
    user("Run it\n\n<added by OpenHands>"),  # 0
    agent("Let me look."),  # 1
    uses("a"),  # 2
    result("a"),  # 3
    said("assistant", {"type": "thinking", "thinking": "hm"}),  # 4
    agent("Done."),  # 5
    user("Again"),  # 6
    agent("Done."),  # 7
)
EVENTS = [
    message("user", "Run it"),
    NOISE,
    message("agent", "Let me look."),
    tool("a"),
    tool("a"),
    finish("Done."),
    NOISE,
    message("user", "Again"),
    finish("Done."),
]


@pytest.mark.parametrize(
    ("kept", "last_row"),
    [(3, "row-1"), (5, "row-3"), (7, "row-5"), (8, "row-6"), (9, "row-7")],
)
def test_finds_the_same_point_in_claudes_history(kept: int, last_row: str) -> None:
    assert cut_point(EVENTS[:kept], HISTORY) == last_row


def test_finds_a_message_that_openhands_joined_from_several() -> None:
    rows = numbered(user("Go"), agent("One. "), uses("a"), result("a"), agent("Two."))

    joined = [message("user", "Go"), tool("a"), finish("One.\n\nTwo.")]

    assert cut_point(joined, rows) == "row-4"


def test_accepts_a_reply_shown_twice() -> None:
    rows = numbered(user("Go"), agent("One."), user("Next"), agent("One."))

    twice = [message("user", "Go"), message("agent", "One."), finish("One.")]

    assert cut_point(twice, rows) == "row-1"


def test_ignores_what_helper_agents_did() -> None:
    helper = {**agent("Found it."), "isSidechain": True}
    rows = numbered(user("Go"), uses("a"), helper, result("a"), agent("Found it."))

    events = [message("user", "Go"), tool("a"), tool("of-helper"), finish("Found it.")]

    assert cut_point(events, rows) == "row-4"


def test_never_mistakes_a_summary_for_a_message() -> None:
    """After a long talk, Claude replaces the old part with a summary that quotes it."""
    summary = {**user("They asked: Next"), "isCompactSummary": True}
    rows = numbered(user("Go"), agent("Yes."), summary, user("Next"), agent("Ok."))

    events = [message("user", "Go"), finish("Yes."), message("user", "Next")]

    assert cut_point(events, rows) == "row-3"


@pytest.mark.parametrize(
    "events",
    [
        [message("user", "Run it"), message("agent", "Never said")],
        [message("user", "Not sent yet")],
    ],
)
def test_refuses_a_message_that_claude_does_not_know(events: list[Any]) -> None:
    with pytest.raises(ForkFailed, match="Claude"):
        cut_point(events, HISTORY)


def test_a_message_sent_while_the_agent_works_waits_for_its_turn() -> None:
    rows = numbered(user("Go"), agent("One."), user("Next"), agent("Ok."))
    events = [message("user", "Go"), message("user", "Next"), finish("One.")]

    assert cut_point(events, rows) == "row-2"


def test_a_hooks_feedback_reached_claude_as_a_message() -> None:
    feedback = "[Stop hook feedback] Run the tests"
    rows = numbered(user("Go"), agent("One."), user(feedback), agent("Two."))
    events = [
        message("user", "Go"),
        message("agent", "One."),
        message("environment", feedback),
        message("environment", "Only shown on the page"),
        finish("Two."),
    ]

    assert cut_point(events, rows) == "row-3"


def test_a_reply_is_never_looked_for_in_a_later_turn() -> None:
    rows = numbered(user("Go"), agent("One."), user("Next"), agent("Secret."))

    with pytest.raises(ForkFailed, match="Claude"):
        cut_point([message("user", "Go"), finish("Secret.")], rows)


def test_refuses_to_cut_a_step_in_half() -> None:
    rows = numbered(user("Go"), agent("Wait."), uses("a"), uses("b"), result("b"))
    events = [message("user", "Go"), message("agent", "Wait."), tool("a"), tool("b")]

    with pytest.raises(ForkFailed, match="middle of a step"):
        cut_point(events, rows)
    assert cut_point(events[:2], rows) == "row-1"


def test_a_failed_turn_does_not_block_later_ones() -> None:
    """OpenHands words the failure itself, and may send the message again."""
    rows = numbered(user("Go"), user("Go"), agent("Yes."), user("Next"), agent("Ok."))
    failed = [message("user", "Go"), message("agent", "ACP error: usage limit")]
    unknown = message("agent", "Something only OpenHands says")
    later = [finish("Yes."), message("user", "Next"), finish("Ok.")]

    assert cut_point(failed, rows) == "row-0"
    assert cut_point([*failed, unknown, *later[:1]], rows) == "row-2"
    assert cut_point([*failed, unknown, *later], rows) == "row-4"


def test_the_same_message_sent_twice_is_two_messages() -> None:
    rows = numbered(user("Again"), agent("One."), user("Again"), agent("Two."))
    events = [message("user", "Again"), finish("One."), message("user", "Again")]

    assert cut_point(events, rows) == "row-2"
    assert cut_point([*events, finish("Two.")], rows) == "row-3"


def test_finds_a_command_and_not_a_later_message_that_quotes_it() -> None:
    command = (
        "<command-message>fix</command-message>\n<command-name>/fix</command-name>\n"
        "<command-args>the bug</command-args>"
    )
    rows = numbered(
        user("Go"),
        user(command),
        user("<local-command-stdout>ok</local-command-stdout>"),
        agent("Fixed."),
        user("I sent /fix the bug"),
    )
    events = [message("user", "Go"), message("user", "/fix the bug")]

    assert cut_point(events, rows) == "row-1"
    assert cut_point([*events, finish("Fixed.")], rows) == "row-3"


def test_an_image_alone_is_not_mistaken_for_an_interruption() -> None:
    stopped = user("[Request interrupted by user]")
    rows = numbered(user("Go"), stopped, said("user", {"type": "image"}), agent("Ok."))

    assert cut_point([message("user", "Go"), message("user", "")], rows) == "row-2"


# The fork itself


@dataclass(frozen=True)
class Context:
    system_message_suffix: str | None = None
    current_datetime: str | None = "now"

    def model_copy(self, *, update: dict[str, Any]) -> "Context":
        return replace(self, **update)


@dataclass(frozen=True)
class Agent:
    acp_server: str = "claude-code"
    agent_context: Context | None = field(default_factory=Context)
    acp_resume_session_id: str | None = None

    def model_copy(self, *, update: dict[str, Any]) -> "Agent":
        return replace(self, **update)


class Events(list[Any]):
    def path_to_root(self, event_id: str) -> list[Any]:
        return self[: int(event_id) + 1]

    def __contains__(self, event_id: object) -> bool:
        return isinstance(event_id, str) and int(event_id) < len(self)


class State:
    def __init__(self, agent_state: dict[str, Any], events: list[Any]) -> None:
        self.agent_state = agent_state
        self.events = Events(events)
        for number, event in enumerate(self.events):
            event.id = f"id-{number}"
        self.leaf_event_id = str(len(events) - 1) if events else None
        self.agent: Any = None
        self.persistence_dir: str | None = None
        self.when_locked: Callable[[], None] = lambda: None

    def __enter__(self) -> None:
        self.when_locked()

    def __exit__(self, *_: object) -> None: ...


class Conversation:
    def __init__(self, session: str | None = SESSION, **agent: Any) -> None:
        saved = {"acp_session_id": session, "acp_session_cwd": "/w"} if session else {}
        self._state = State({**saved, "acp_suffix_installed": True}, EVENTS)
        self.agent = Agent(**agent)
        self.asked: list[str | None] = []
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def fork(self, *, from_event_id: str | None = None, **_: Any) -> "Conversation":
        self.asked.append(from_event_id)
        made = Conversation()
        made.agent = self.agent
        made._state.agent_state = dict(self._state.agent_state)
        return made


def write_history(home: Path, session: str = SESSION) -> Path:
    folder = home / "projects/-w"
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"{session}.jsonl"
    file.write_text("".join(json.dumps(row) + "\n" for row in HISTORY))
    return file


@pytest.fixture
def copies(tmp_path: Path) -> list[tuple[str, str]]:
    write_history(tmp_path)
    return []


@pytest.fixture
def fork(tmp_path: Path, copies: list[tuple[str, str]]) -> Callable[..., Any]:
    def copy(session: str, up_to: str) -> str:
        copies.append((session, up_to))
        write_history(tmp_path, COPY)
        return COPY

    return wrap(Conversation.fork, tmp_path, copy, Context)


def test_gives_the_fork_its_own_session(
    fork: Callable[..., Any], copies: list[tuple[str, str]]
) -> None:
    source = Conversation(acp_resume_session_id=SESSION)

    made = fork(source, from_event_id="2", title="A branch")

    assert made._state.agent_state["acp_session_id"] == COPY
    assert source._state.agent_state["acp_session_id"] == SESSION
    assert made.agent.acp_resume_session_id is None
    assert copies == [(SESSION, "row-1")]


def test_a_whole_fork_ends_where_the_conversation_was(
    fork: Callable[..., Any], copies: list[tuple[str, str]]
) -> None:
    """Not where it is by the time Claude's history is copied."""
    source = Conversation()

    fork(source)

    assert copies == [(SESSION, "row-7")]
    assert source.asked == ["8"]


@pytest.mark.parametrize("context", [None, Context("Be nice.")])
def test_tells_the_fork_once_that_it_shares_the_files(
    fork: Callable[..., Any], context: Context | None
) -> None:
    source = Conversation(agent_context=context)

    again = fork(fork(source, from_event_id="2"), from_event_id="2")

    told = again.agent.agent_context.system_message_suffix
    assert told.count(NOTE) == 1
    assert context is None or told.startswith("Be nice.")
    assert again._state.agent is again.agent
    assert again._state.agent_state["acp_suffix_installed"] is False
    assert source.agent.agent_context is context


@pytest.mark.parametrize(("point", "last"), [("4", "id-0"), ("8", "id-7")])
def test_never_sends_an_old_message_again(
    fork: Callable[..., Any], point: str, last: str
) -> None:
    """OpenHands sends what follows the last message it remembers sending."""
    source = Conversation()
    source._state.agent_state |= {
        "acp_last_prompt_user_message_id": "id-7",
        # While the original is working
        "acp_inflight_prompt_user_message_id": "id-7",
        "acp_supersede_inflight_prompt": True,
    }

    made = fork(source, from_event_id=point)

    state = made._state.agent_state
    assert state["acp_last_prompt_user_message_id"] == last
    assert not {k for k in state if "inflight" in k}


def test_waits_for_an_agent_that_is_starting(fork: Callable[..., Any]) -> None:
    source = Conversation(session=None)

    def started() -> None:
        source._state.agent_state["acp_session_id"] = SESSION

    source._state.when_locked = started
    guarded = guard(fork, Conversation.fork, TESTED_VERSION, Refused)

    assert guarded(source)._state.agent_state["acp_session_id"] == COPY


@pytest.mark.parametrize("separator", ["\u2028", "\u0085"])
def test_reads_every_character_claude_writes(
    fork: Callable[..., Any], tmp_path: Path, separator: str
) -> None:
    rows = numbered(*HISTORY[:7], agent(f"Do{separator}ne."))
    lines = (json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    write_history(tmp_path).write_text("".join(lines), encoding="utf-8")

    assert fork(Conversation())._state.agent_state["acp_session_id"] == COPY


def test_a_fork_from_the_start_begins_a_new_session(
    fork: Callable[..., Any], copies: list[tuple[str, str]]
) -> None:
    source = Conversation()
    source._state.events = Events([NOISE, *EVENTS])

    made = fork(source, from_event_id="0")

    assert "acp_session_id" not in made._state.agent_state
    assert copies == []


def test_a_conversation_without_a_session_forks_as_before(
    fork: Callable[..., Any], copies: list[tuple[str, str]]
) -> None:
    made = fork(Conversation(session=None), from_event_id="2")

    assert "acp_session_id" not in made._state.agent_state
    assert copies == []


@pytest.mark.parametrize(
    "source",
    [
        Conversation(acp_server="codex"),
        Conversation(session="../../secret"),
        Conversation(session="33333333-3333-4333-8333-333333333333"),
    ],
    ids=["another agent", "not an ID", "its history is gone"],
)
def test_makes_no_fork_that_would_share_a_session(
    fork: Callable[..., Any], source: Conversation
) -> None:
    with pytest.raises(ForkFailed):
        fork(source, from_event_id="2")

    assert source.asked == []


def test_leaves_no_copy_behind_when_openhands_cannot_fork(
    tmp_path: Path, copies: list[tuple[str, str]]
) -> None:
    def broken(*_: Any, **__: Any) -> None:
        raise OSError("disk full")

    kept = write_history(tmp_path)

    def copy(_session: str, _up_to: str) -> str:
        write_history(tmp_path, COPY)
        return COPY

    with pytest.raises(OSError, match="disk full"):
        wrap(broken, tmp_path, copy, Context)(Conversation(), from_event_id="2")

    assert list(tmp_path.glob("projects/*/*")) == [kept]


class Refused(Exception): ...


def test_tells_the_page_why_there_is_no_fork(fork: Callable[..., Any]) -> None:
    guarded = guard(fork, Conversation.fork, TESTED_VERSION, Refused)

    with pytest.raises(Refused, match="Only conversations with Claude Code"):
        guarded(Conversation(acp_server="codex"))
    assert guarded(Conversation())._state.agent_state["acp_session_id"] == COPY


def test_an_untested_openhands_forks_only_what_has_no_session(
    fork: Callable[..., Any], copies: list[tuple[str, str]]
) -> None:
    guarded = guard(fork, Conversation.fork, "9.9.9", Refused)

    with pytest.raises(Refused, match="until it is tested"):
        guarded(Conversation())
    assert guarded(Conversation(session=None))
    assert copies == []


def test_removes_a_fork_that_still_shares_its_session(
    tmp_path: Path, fork: Callable[..., Any]
) -> None:
    folder = tmp_path / "fork"
    folder.mkdir()
    made = Conversation(agent_context="unexpected")
    made._state.persistence_dir = str(folder)
    source = Conversation()

    def broken(*_: Any, **__: Any) -> Conversation:
        return made

    with pytest.raises(AttributeError):
        wrap(broken, tmp_path, lambda *_: COPY, Context)(source)

    assert made.closed
    assert not folder.exists()


def program(tmp_path: Path, body: str) -> list[str]:
    script = tmp_path / "copy.sh"
    script.write_text(f"#!/bin/sh\n{body}\n")
    return ["/bin/sh", str(script)]


def test_reads_the_new_session_from_the_copy_program(tmp_path: Path) -> None:
    command = program(tmp_path, f'[ "$1 $2" = "{SESSION} row-1" ] && echo {COPY}')

    assert copy_session(SESSION, "row-1", command) == COPY


@pytest.mark.parametrize("body", ["exit 1", "echo oops", f"echo {SESSION}", "sleep 5"])
def test_refuses_when_the_copy_fails(tmp_path: Path, body: str) -> None:
    with pytest.raises(ForkFailed):
        copy_session(SESSION, "row-1", program(tmp_path, body), timeout=1)
