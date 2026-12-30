from datetime import UTC, datetime, timedelta

import pytest

from notion_station.rules import (
    MAX_TASKS_PER_DAY,
    TIME_LIMIT,
    Run,
    Step,
    branch_name,
    may_start,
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
    assert next_step(RUN, status, NOW).step is Step.WAIT


def test_finished_work_is_delivered_even_when_late() -> None:
    assert next_step(RUN, "finished", NOW).step is Step.DELIVER
    assert next_step(RUN, "finished", LATE).step is Step.DELIVER


@pytest.mark.parametrize("status", ["idle", "running", "something-new"])
def test_stops_a_task_that_passes_the_time_limit(status: str) -> None:
    decision = next_step(RUN, status, LATE)

    assert decision.step is Step.STOP
    assert "45 minutes" in decision.reason


@pytest.mark.parametrize(
    "status", ["error", "stuck", "paused", "waiting_for_confirmation", "deleting"]
)
def test_blocks_with_a_reason_when_the_agent_cannot_go_on(status: str) -> None:
    decision = next_step(RUN, status, NOW)

    assert decision.step is Step.BLOCK
    assert decision.reason


def test_launches_a_recorded_task_that_never_started() -> None:
    assert next_step(NOT_LAUNCHED, None, NOW).step is Step.LAUNCH


def test_does_not_start_again_when_the_session_was_deleted() -> None:
    assert next_step(RUN, None, NOW).step is Step.BLOCK


def test_gives_up_on_a_task_that_would_not_start() -> None:
    assert next_step(NOT_LAUNCHED, None, LATE).step is Step.BLOCK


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
    decision = next_step(RUN, "paused", LATE)

    assert decision.step is Step.BLOCK
    assert "45 minutes" in decision.reason
