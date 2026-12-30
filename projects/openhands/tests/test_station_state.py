from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notion_station.rules import Run
from notion_station.state import KEEP_STARTS_FOR, State, StateError, Store

NOW = datetime(2027, 1, 5, 12, 0, tzinfo=UTC)
RUN = Run("page", "Fix “it” 🐛", "c-1", NOW, is_launched=False)


def test_starts_empty(tmp_path: Path) -> None:
    assert Store(tmp_path).load() == State()


def test_remembers_a_run_across_restarts(tmp_path: Path) -> None:
    state = State().start(RUN)

    Store(tmp_path).save(state)

    assert Store(tmp_path).load() == state
    assert state.current == RUN
    assert state.starts == (NOW,)


def test_finishing_keeps_the_start_for_the_daily_limit(tmp_path: Path) -> None:
    state = State().start(RUN).finish()

    assert state.current is None
    assert state.starts == (NOW,)


def test_launching_again_does_not_count_twice() -> None:
    state = State().start(RUN).mark_launched()

    assert state.current == replace(RUN, is_launched=True)
    assert state.starts == (NOW,)


def test_forgets_old_starts() -> None:
    old = State(starts=(NOW - KEEP_STARTS_FOR - timedelta(seconds=1),))

    assert old.start(RUN).starts == (NOW,)


@pytest.mark.parametrize("content", ["", "{", "[]", '{"current": {}, "starts": []}'])
def test_refuses_a_damaged_file_instead_of_starting_over(
    tmp_path: Path, content: str
) -> None:
    (tmp_path / "state.json").write_text(content)

    with pytest.raises(StateError):
        Store(tmp_path).load()


def test_a_failed_save_keeps_the_previous_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path)
    store.save(State().start(RUN))

    def fail(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(StateError):
        store.save(State())

    assert store.load().current == RUN
    assert [path.name for path in tmp_path.iterdir()] == ["state.json"]


def test_takes_new_tasks_only_when_switched_on(tmp_path: Path) -> None:
    store = Store(tmp_path)
    assert not store.is_switched_on()

    (tmp_path / "on").touch()

    assert store.is_switched_on()
