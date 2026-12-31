"""Which view the tasks come from, once the owner changed it on the board."""

from pathlib import Path

import pytest

from harness_helper.adaptor.files import ViewChoice
from harness_helper.domain.errors import StateError
from harness_helper.domain.view import view_id_in

OLD, NEW = "0" * 31 + "1", "00000000-0000-0000-0000-000000000002"


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        (f"https://www.notion.so/me/{OLD}?v={'0' * 31}2&source=copy_link", NEW),
        (f"https://app.notion.com/p/me/x-{OLD}?pvs=4&v={NEW}", NEW),
        (f"https://www.notion.so/me/{OLD}", None),
        ("https://www.notion.so/x?v=for-agents", None),
        (f"notion?v={NEW}", None),
        ("https://[bad?v=1", None),
    ],
)
def test_finds_the_view_in_a_link(link: str, expected: str | None) -> None:
    assert view_id_in(link) == expected


def test_uses_the_setting_until_the_owner_chooses(tmp_path: Path) -> None:
    choice = ViewChoice(tmp_path, OLD)

    assert choice.view_id() == OLD
    choice.save(NEW)
    assert choice.view_id() == NEW


def test_the_other_service_can_read_the_choice(tmp_path: Path) -> None:
    """On the cluster, they are different users of one group."""
    ViewChoice(tmp_path, OLD).save(NEW)

    (file,) = tmp_path.iterdir()
    assert file.stat().st_mode & 0o777 == 0o640


def test_a_newer_setting_wins(tmp_path: Path) -> None:
    ViewChoice(tmp_path, OLD).save(NEW)

    assert ViewChoice(tmp_path, "other").view_id() == "other"


@pytest.mark.parametrize("content", ["", "[]", '{"view": "x", "instead_of": "old"}'])
def test_never_guesses_a_view(tmp_path: Path, content: str) -> None:
    """The setting may be the view of another tool, whose tasks it would take."""
    choice = ViewChoice(tmp_path, "old")
    choice.save(NEW)
    next(tmp_path.iterdir()).write_text(content)

    with pytest.raises(StateError):
        choice.view_id()


def test_says_when_it_cannot_save(tmp_path: Path) -> None:
    with pytest.raises(StateError):
        ViewChoice(tmp_path / "missing", OLD).save(NEW)


def test_a_choice_from_before_a_newer_setting_never_comes_back(tmp_path: Path) -> None:
    ViewChoice(tmp_path, OLD).save(NEW)
    ViewChoice(tmp_path, OLD).forget_replaced()
    assert ViewChoice(tmp_path, OLD).view_id() == NEW

    ViewChoice(tmp_path, "other").forget_replaced()
    assert ViewChoice(tmp_path, OLD).view_id() == OLD
    ViewChoice(tmp_path, OLD).forget_replaced()  # Nothing is left to forget
