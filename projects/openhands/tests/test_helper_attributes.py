"""The other columns of a task, as the task board shows them."""

from typing import Any

import pytest
from fake_notion import FakeNotion, text

from harness_helper.adaptor.notion_attributes import attributes, tags
from harness_helper.domain.models import Value


def option(name: str) -> dict[str, str]:
    return {"name": name}


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        ("select", option("High"), [Value("High", is_tag=True)]),
        ("select", None, []),
        ("multi_select", [option("a"), option("b")], ["a", "b"]),
        ("status", option("On"), ["On"]),
        ("date", {"start": "2027-01-05", "end": None}, ["5 January 2027"]),
        (
            "date",
            {"start": "2027-01-05T09:30:00.000+01:00", "end": "2027-01-06"},
            ["5 January 2027, 09:30 to 6 January 2027"],
        ),
        ("created_time", "2027-01-05T09:30:00.000Z", ["5 January 2027"]),
        ("people", [{"name": "Sam"}, {"id": "bot"}], ["Sam", "Someone"]),
        ("created_by", {"name": "Sam"}, ["Sam"]),
        ("number", 0, ["0"]),
        ("number", 2.5, ["2.5"]),
        ("number", None, []),
        ("checkbox", False, ["No"]),
        ("url", "https://x.y", [Value("https://x.y", "https://x.y")]),
        ("url", "javascript:alert(1)", ["javascript:alert(1)"]),
        ("email", "a@example.com", ["a@example.com"]),
        ("rich_text", [{"plain_text": "Some "}, {"plain_text": "text"}], ["Some text"]),
        ("rich_text", [], []),
        ("unique_id", {"prefix": "T", "number": 4}, ["T-4"]),
        ("unique_id", {"prefix": None, "number": 4}, ["4"]),
        ("relation", [{"id": "1"}, {"id": "2"}], ["2 linked"]),
        (
            "files",
            [
                {"name": "a.png", "external": {"url": "https://x.y/a.png"}},
                # This address stops working after an hour
                {"name": "b.png", "file": {"url": "https://s3/b?X-Amz-Date=1"}},
            ],
            [Value("a.png", "https://x.y/a.png"), Value("b.png")],
        ),
        ("formula", {"type": "string", "string": "x"}, ["x"]),
        ("formula", {"type": "boolean", "boolean": True}, ["Yes"]),
        (
            "rollup",
            {"type": "array", "array": [{"type": "number", "number": 1}]},
            ["1"],
        ),
        ("button", {}, None),
        ("something_new", {"a": 1}, None),
        ("formula", {"type": "something_new", "something_new": 1}, []),
        # An answer that isn't as documented must not take the whole task away
        ("date", {"start": "soon"}, None),
        ("select", "High", None),
    ],
)
def test_shows_every_kind_of_column(kind: str, value: Any, expected: Any) -> None:
    found = attributes({"It": {"type": kind, kind: value}})

    if expected is None:
        assert found == ()
        return
    (attribute,) = found
    assert attribute.name == "It"
    if expected and isinstance(expected[0], str):
        assert [value.text for value in attribute.values] == expected
    else:
        assert list(attribute.values) == expected


def test_leaves_out_what_the_page_shows_elsewhere() -> None:
    url = {"type": "url", "url": None}
    columns = {
        "Zone": {"type": "select", "select": None},
        "Area": {"type": "select", "select": option("Web")},
        "Name": {"type": "title", "title": []},
        "Status": {"type": "status", "status": option("To Do")},
        "Pull request": url,
        "Conversation": url,
        "Archived": {"type": "checkbox", "checkbox": False},
    }

    # In the same order each time, whatever Notion does
    assert [each.name for each in attributes(columns)] == ["Area", "Zone"]


def test_shows_the_tasks_id_before_the_rest() -> None:
    columns = {
        "Area": {"type": "select", "select": option("Web")},
        "Task ID": {"type": "unique_id", "unique_id": {"prefix": "HEX", "number": 7}},
    }

    assert [each.name for each in attributes(columns)] == ["Task ID", "Area"]


def test_a_card_shows_choices_but_not_the_agent() -> None:
    columns = {
        "Agent": {"type": "select", "select": option("OpenHands")},
        "Priority": {"type": "select", "select": option("High")},
        "Area": {"type": "multi_select", "multi_select": [option(c) for c in "abcd"]},
        "Notes": {"type": "rich_text", "rich_text": [{"plain_text": "long"}]},
    }

    assert tags(columns) == ("a", "b", "c", "d")


@pytest.mark.parametrize(
    ("columns", "expected"),
    [
        ({"Owner": {"type": "people", "people": [{"name": "Ana\n B"}]}}, ("Ana B",)),
        # Without the permission to read names
        ({"Owner": {"type": "people", "people": [{"id": "1"}]}}, ()),
        ({"Owner": {"type": "rich_text", "rich_text": [text("Ana")]}}, ()),
        ({}, ()),
    ],
    ids=["one", "no name", "another type", "no such column"],
)
def test_reads_who_owns_a_task(columns: dict[str, Any], expected: Any) -> None:
    notion = FakeNotion()
    notion.add(1, "To Do", **columns)

    assert [task.owners for task in notion.board().tasks()] == [expected]
