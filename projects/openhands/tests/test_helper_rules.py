import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from harness_helper.domain.models import Comment, Run, Task
from harness_helper.domain.prompts import (
    MAX_FAILURE,
    MAX_QUOTE,
    agent_comment,
    failed,
    split_comment,
)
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


@pytest.mark.parametrize(
    ("why", "shown"),
    [
        ("", "The agent stopped with an error."),
        (" \n ", "The agent stopped with an error."),
        ("400\n  Bad `model`", "The agent stopped with an error:\n\n`400 Bad 'model'`"),
    ],
    ids=["unknown", "blank", "lines and code marks"],
)
def test_shows_an_error_as_one_line(why: str, shown: str) -> None:
    assert failed(why) == shown


def test_cuts_a_long_error_short() -> None:
    shown = failed("a" * (MAX_FAILURE + 1))

    assert shown.endswith(f"\n\n`{'a' * MAX_FAILURE}…`")


@pytest.mark.parametrize(
    "secret",
    [
        "sk-ant-api03-abc_DEF-123",
        "sk-proj-********************wxyz",
        "xai-abcdef123456",
        "ghs_abcdef123456",
        "github_pat_11ABC_def456",
        "ntn_123456abcdef",
        "eyJhbGciOi.eyJzdWIi.sflKxw-_",
        "AKIAAAAAAAAAAAAAAAAA",
        "AIzaSyA1234567890abcdefghijk",
        "xoxb-1234567890-abcdef",
        "hf_abcdefghijkl",
        "ya29.a0AbCdEf_wxyz",
        "secret_abc123def456",
    ],
)
def test_never_shows_a_key_that_an_error_quotes(secret: str) -> None:
    shown = failed(f"Incorrect API key provided: {secret}. Get one at https://x.ai.")

    assert "`Incorrect API key provided: [hidden]" in shown
    assert secret[-4:] not in shown


@pytest.mark.parametrize(
    ("why", "shown"),
    [
        ("Authorization: Bearer abc.123", "Authorization: Bearer [hidden]"),
        ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "Authorization: Basic [hidden]"),
        ("x-api-key: aaaa1111aaaa1111", "x-api-key: [hidden]"),
        ('{"api_key": "aaaa1111aaaa"}', '{"api_key": "[hidden]"}'),
        ("AWS_SECRET_ACCESS_KEY=aaaa/1111/aaaa/11", "AWS_SECRET_ACCESS_KEY=[hidden]"),
        (
            "at https://me:pass@h.example/x?key=q1",
            "at https://[hidden]@h.example/x?key=[hidden]",
        ),
    ],
)
def test_hides_what_a_name_says_is_secret(why: str, shown: str) -> None:
    assert f"`{shown}`" in failed(why)


def test_a_huge_error_does_not_hold_up_the_rest() -> None:
    begun = time.process_time()

    failed("eyJ-" * 10_000)

    assert time.process_time() - begun < 1


@pytest.mark.parametrize(
    "why",
    [
        "The 'gpt-5.6-terra' model is not supported",
        "claude-haiku-5-5-20260101 hit its limit (req_011CSHoEeqs5)",
        "Ask-anything task-list risk-free",
        "max_tokens: 200000 > 128000, which is the limit",
        "aws secret_access_key is missing",
        "Missing bearer token in header",
        "Bearer authentication is required",
        "Invalid API key: not found",
        "What happened?See https://h.example/docs",
    ],
)
def test_keeps_what_helps_to_find_the_cause(why: str) -> None:
    assert f"`{why}`" in failed(why)
