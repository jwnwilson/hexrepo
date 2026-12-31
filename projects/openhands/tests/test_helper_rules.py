from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from harness_helper.domain.models import Comment, Run, Task
from harness_helper.domain.prompts import MAX_QUOTE, agent_comment, split_comment
from harness_helper.domain.rules import (
    MAX_TASKS_PER_DAY,
    TIME_LIMIT,
    Step,
    branch_name,
    is_settled,
    may_start,
    new_replies,
    next_step,
)

NOW = datetime(2027, 1, 5, 12, 0, tzinfo=UTC)
RUN = Run(
    page_id="1f0c2a7e-0000-4000-8000-00000000abcd",
    title="Fix the footer",
    conversation_id="c-1",
    started_at=NOW - timedelta(minutes=5),
    is_launched=True,
)
NOT_LAUNCHED = Run(RUN.page_id, RUN.title, "c-1", RUN.started_at, is_launched=False)
LATE = NOW + TIME_LIMIT


@pytest.mark.parametrize("status", ["idle", "running"])
def test_waits_while_the_agent_works(status: str) -> None:
    assert next_step(RUN, status, NOW, "OpenHands").step is Step.WAIT


def test_finished_work_is_delivered_even_when_late() -> None:
    assert next_step(RUN, "finished", NOW, "OpenHands").step is Step.DELIVER
    assert next_step(RUN, "finished", LATE, "OpenHands").step is Step.DELIVER


@pytest.mark.parametrize("status", ["idle", "running", "something-new"])
def test_stops_a_task_that_passes_the_time_limit(status: str) -> None:
    decision = next_step(RUN, status, LATE, "OpenHands")

    assert decision.step is Step.STOP
    assert "90 minutes" in decision.reason


@pytest.mark.parametrize(
    "status", ["error", "stuck", "paused", "waiting_for_confirmation", "deleting"]
)
def test_blocks_with_a_reason_when_the_agent_cannot_go_on(status: str) -> None:
    decision = next_step(RUN, status, NOW, "OpenHands")

    assert decision.step is Step.BLOCK
    assert decision.reason


def test_launches_a_recorded_task_that_never_started() -> None:
    assert next_step(NOT_LAUNCHED, None, NOW, "OpenHands").step is Step.LAUNCH


def test_does_not_start_again_when_the_session_was_deleted() -> None:
    assert next_step(RUN, None, NOW, "OpenHands").step is Step.BLOCK


def test_gives_up_on_a_task_that_would_not_start() -> None:
    assert next_step(NOT_LAUNCHED, None, LATE, "OpenHands").step is Step.BLOCK


def test_daily_limit_counts_only_today() -> None:
    today = [NOW - timedelta(hours=hour) for hour in range(MAX_TASKS_PER_DAY)]
    yesterday = [NOW - timedelta(days=1)] * MAX_TASKS_PER_DAY

    assert may_start(yesterday, NOW)
    assert may_start([*yesterday, *today[1:]], NOW)
    assert not may_start(today, NOW)


def test_branch_is_the_same_for_every_attempt_at_a_page() -> None:
    dashed = "1f0c2a7e-0000-4000-8000-00000000abcd"

    expected = "agent/notion-1f0c2a7e00004000800000000000abcd"
    assert branch_name(dashed) == expected
    assert branch_name(dashed.replace("-", "").upper()) == expected


def test_still_gives_the_time_limit_as_the_reason_after_stopping() -> None:
    decision = next_step(RUN, "paused", LATE, "OpenHands")

    assert decision.step is Step.BLOCK
    assert "90 minutes" in decision.reason


@pytest.mark.parametrize(("seconds", "expected"), [(179, False), (180, True)])
def test_waits_until_nobody_is_editing(seconds: int, expected: bool) -> None:
    task = Task("p1", "Footer", "To Do", NOW - timedelta(seconds=seconds), None)

    assert is_settled(task, NOW) is expected


OWNER_FIRST = Comment("a", "Use blue", is_ours=False)
OURS = Comment("b", "Which blue?", is_ours=True)
OWNER_LAST = Comment("c", "Navy", is_ours=False)


@pytest.mark.parametrize(
    ("seen", "expected"),
    [
        ({"a"}, (OWNER_LAST,)),
        (set(), (OWNER_FIRST, OWNER_LAST)),
        # No record of the task, so go by what we last said
        (None, (OWNER_LAST,)),
    ],
)
def test_finds_replies_the_agent_has_not_had(
    seen: set[str] | None, expected: tuple[Comment, ...]
) -> None:
    comments = (OWNER_FIRST, OURS, OWNER_LAST)

    assert new_replies(comments, seen, is_in_review=True) == expected


@pytest.mark.parametrize(
    ("status", "after"),
    [("finished", Step.DELIVER), ("error", Step.BLOCK), ("paused", Step.BLOCK)],
)
def test_the_last_turns_status_does_not_end_a_new_one(status: str, after: Step) -> None:
    def step_at(seconds: int) -> Step:
        now = RUN.started_at + timedelta(seconds=seconds)
        return next_step(RUN, status, now, "OpenHands").step

    assert step_at(59) is Step.WAIT
    assert step_at(60) is after


@pytest.mark.parametrize("tool", ["OpenHands", "Pi Roam"])
def test_texts_name_the_tool(tool: str) -> None:
    def reason(run: Run, status: str | None, now: datetime = NOW) -> str:
        return next_step(run, status, now, tool).reason

    reply = replace(NOT_LAUNCHED, is_reply=True)

    assert reason(RUN, "paused") == f"The session was paused in {tool}."
    assert reason(RUN, "waiting_for_confirmation") == (
        f"The agent is waiting for you in {tool}."
    )
    assert reason(RUN, None) == f"The session was deleted in {tool}."
    assert reason(NOT_LAUNCHED, None, LATE) == f"{tool} would not start the session."
    assert reason(reply, None) == (
        f"{tool} would not take your reply. Please send it again."
    )
    assert reason(reply, "finished", LATE) == reason(reply, None)
    comment = agent_comment("a" * (MAX_QUOTE + 1), "https://h/c", tool)
    assert comment.endswith(f"[Read the rest in {tool}](https://h/c)")
    # Longer than one Notion comment, which is no reason to cut it
    assert agent_comment("a" * 5000, "https://h/c", tool) == "a" * 5000


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        ("short", ("short",)),
        ("one two\nthree\n\nfour five", ("one two\nthree", "four five")),
        ("one two x\nthree four", ("one two x", "three four")),
        ("one two three four", ("one two three", "four")),
        ("x" * 40, ("x" * 16, "x" * 16, "x" * 8)),
        ("one two x\n    three", ("one two x", "    three")),
        # An early break would leave a comment of one word
        ("Hi\n\none two three four", ("Hi\n\none two", "three four")),
    ],
    ids=["fits", "paragraph", "line", "word", "one long word", "indent", "early break"],
)
def test_splits_long_comments_where_a_reader_would(
    text: str, parts: tuple[str, ...]
) -> None:
    assert split_comment(text, limit=16) == parts
