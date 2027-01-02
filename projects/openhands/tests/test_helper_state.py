from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from harness_helper.adaptor.files import FileStore
from harness_helper.domain.errors import StateError
from harness_helper.domain.models import Run
from harness_helper.domain.state import KEEP_STARTS_FOR, Record, State, Wait

NOW = datetime(2027, 1, 5, 12, 0, tzinfo=UTC)
RUN = Run(
    "page",
    "Fix “it” 🐛",
    "c-1",
    NOW,
    is_launched=False,
    message="Do “it”",
    needs_sandbox=True,
)
RECORD = Record(seen=("a", "b"), digest="1f")


def test_starts_empty(tmp_path: Path) -> None:
    assert FileStore(tmp_path).load() == State()


def test_remembers_a_run_across_restarts(tmp_path: Path) -> None:
    waits = {"other": Wait(NOW, 2)}
    state = State(waits=waits).start(RUN, RECORD)

    FileStore(tmp_path).save(state)

    assert FileStore(tmp_path).load() == state
    assert state.current == RUN
    assert state.starts == (NOW,)
    assert state.records == {"page": RECORD}
    assert state.sandboxes == {"c-1": "page"}


def test_the_board_can_read_it_as_another_user_in_the_group(tmp_path: Path) -> None:
    FileStore(tmp_path).save(State())

    assert (tmp_path / "state.json").stat().st_mode & 0o777 == 0o640


def test_finishing_keeps_the_start_for_the_daily_limit(tmp_path: Path) -> None:
    state = State().start(RUN, RECORD).finish()

    assert state.current is None
    assert state.starts == (NOW,)


def test_a_turn_counts_once_and_lasts_from_when_it_was_sent() -> None:
    state = State().start(RUN, RECORD).mark_launched(NOW + timedelta(minutes=5))

    assert state.current == replace(
        RUN, is_launched=True, started_at=NOW + timedelta(minutes=5)
    )
    assert state.starts == (NOW,)


def test_forgets_old_starts() -> None:
    old = State(starts=(NOW - KEEP_STARTS_FOR - timedelta(seconds=1),))

    assert old.start(RUN, RECORD).starts == (NOW,)


@pytest.mark.parametrize(
    "content",
    [
        "",
        "{",
        "[]",
        '{"current": {}, "starts": []}',
        '{"current": null, "starts": [], "records": []}',
    ],
)
def test_refuses_a_damaged_file_instead_of_starting_over(
    tmp_path: Path, content: str
) -> None:
    (tmp_path / "state.json").write_text(content)

    with pytest.raises(StateError):
        FileStore(tmp_path).load()


def test_a_failed_save_keeps_the_previous_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FileStore(tmp_path)
    store.save(State().start(RUN, RECORD))

    def fail(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(StateError):
        store.save(State())

    assert store.load().current == RUN
    assert [path.name for path in tmp_path.iterdir()] == ["state.json"]


def test_takes_new_tasks_only_when_switched_on(tmp_path: Path) -> None:
    store = FileStore(tmp_path)
    assert not store.is_switched_on()

    (tmp_path / "on").touch()

    assert store.is_switched_on()


def test_reads_a_file_from_before_replies_existed(tmp_path: Path) -> None:
    (tmp_path / "state.json").write_text('{"current": null, "starts": []}')

    assert FileStore(tmp_path).load() == State()


def test_a_reply_does_not_count_towards_the_daily_limit() -> None:
    reply = replace(RUN, is_reply=True)

    state = State().start(reply, RECORD)

    assert state.current == reply
    assert state.starts == ()


def test_forgets_a_task_that_is_done() -> None:
    state = State(records={"page": RECORD, "other": RECORD})

    assert state.forget("page").records == {"other": RECORD}
    assert state.forget("unknown") == state
