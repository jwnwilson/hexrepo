"""The columns of a Notion board, and how a task board shows the extra ones."""

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from typing import Any

from harness_helper.adaptor.notion_markdown import plain, safe_link
from harness_helper.domain.models import Attribute, Value
from harness_helper.domain.projects import tidy

STATUS = "Status"
PULL_REQUEST = "Pull request"
CONVERSATION = "Conversation"
ARCHIVED = "Archived"
AGENT = "Agent"
PROJECT = "Project"  # Optional
SANDBOX = "Sandbox"  # Optional
OWNER_COLUMN = "Owner"  # Optional
# What the page of a task shows in a place of its own
SHOWN_ELSEWHERE = (STATUS, PULL_REQUEST, CONVERSATION, ARCHIVED)
ID = "unique_id"  # Notion numbers the tasks itself, and allows one such column
CHOICES = ("select", "multi_select")
MAX_TAGS = 4  # On a card


def _day(moment: str) -> str:
    day = datetime.fromisoformat(moment)
    date = f"{day.day} {day:%B %Y}"
    return f"{date}, {day:%H:%M}" if "T" in moment else date


def _period(date: Any) -> str:
    return " to ".join(_day(date[end]) for end in ("start", "end") if date.get(end))


def _person(person: Any) -> str:
    return person.get("name") or "Someone"


def _number(item: Any) -> str:
    return "-".join(str(p) for p in (item["prefix"], item["number"]) if p is not None)


def _file(file: Any) -> Value:
    # Notion's own address for a file soon stops working
    return Value(file["name"], safe_link(file.get("external", {}).get("url")))


def _text(show: Callable[[Any], str]) -> Callable[[Any], tuple[Value, ...]]:
    def values(value: Any) -> tuple[Value, ...]:
        text = show(value)
        return (Value(text),) if text else ()

    return values


def _yes_or_no(value: Any) -> str:
    return "Yes" if value else "No"


def _nested(value: Any) -> tuple[Value, ...]:
    """A formula or rollup holds a value of another kind."""
    return _values(value) or ()


def _linked(pages: Any) -> str:
    return f"{len(pages)} linked" if pages else ""


SHOW: Mapping[str, Callable[[Any], Iterable[Value]]] = {
    "select": lambda option: (Value(option["name"], is_tag=True),),
    "multi_select": lambda all_: [Value(each["name"], is_tag=True) for each in all_],
    "status": lambda option: (Value(option["name"], is_tag=True),),
    "date": _text(_period),
    "created_time": _text(lambda moment: _day(moment[:10])),
    "last_edited_time": _text(lambda moment: _day(moment[:10])),
    "people": lambda people: [Value(_person(person)) for person in people],
    "created_by": _text(_person),
    "last_edited_by": _text(_person),
    "number": _text(str),
    "checkbox": _text(_yes_or_no),
    "boolean": _text(_yes_or_no),
    "url": lambda link: (Value(link, safe_link(link)),),
    "email": _text(str),
    "phone_number": _text(str),
    "string": _text(str),
    "rich_text": _text(plain),
    "title": _text(plain),
    "unique_id": _text(_number),
    "relation": _text(_linked),
    "files": lambda files: [_file(file) for file in files],
    "formula": _nested,
    "rollup": _nested,
    "array": lambda items: [each for item in items for each in _nested(item)],
}


def _values(column: Any) -> tuple[Value, ...] | None:
    """None for a kind of column that has nothing to show, such as a button."""
    kind = column["type"]
    if kind not in SHOW:
        return None
    value = column[kind]
    if value is None:
        return ()
    try:
        return tuple(SHOW[kind](value))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None  # Better one column less than no task


def _id_first(item: tuple[str, Any]) -> tuple[bool, str]:
    name, column = item
    return column["type"] != ID, name


def id_columns(columns: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(name for name, column in columns.items() if column["type"] == ID)


def task_id(columns: Mapping[str, Any]) -> str:
    """Such as HEX-7. Empty without a column for it."""
    found = [
        each.text
        for name in id_columns(columns)
        for each in _values(columns[name]) or ()
    ]
    return found[0] if found else ""


def project_columns(columns: Mapping[str, Any]) -> tuple[str, ...]:
    """Only a select, because a task belongs to one project at most."""
    return (PROJECT,) if columns.get(PROJECT, {}).get("type") == "select" else ()


def project(columns: Mapping[str, Any]) -> str:
    found = [
        each.text
        for name in project_columns(columns)
        for each in _values(columns[name]) or ()
    ]
    return tidy(found[0]) if found else ""


def sandbox_columns(columns: Mapping[str, Any]) -> tuple[str, ...]:
    return (SANDBOX,) if columns.get(SANDBOX, {}).get("type") == "checkbox" else ()


def needs_sandbox(columns: Mapping[str, Any]) -> bool:
    return any(columns[name]["checkbox"] for name in sandbox_columns(columns))


def owner_columns(columns: Mapping[str, Any]) -> tuple[str, ...]:
    is_there = columns.get(OWNER_COLUMN, {}).get("type") == "people"
    return (OWNER_COLUMN,) if is_there else ()


def owners(columns: Mapping[str, Any]) -> tuple[str, ...]:
    """Their names, each on one line. Without those that Notion doesn't name."""
    people = (
        each for name in owner_columns(columns) for each in columns[name]["people"]
    )
    names = (" ".join((person.get("name") or "").split()) for person in people)
    return tuple(filter(None, names))


def attributes(columns: Mapping[str, Any]) -> tuple[Attribute, ...]:
    """The ID, then by name, because Notion promises no order."""
    shown = (
        (name, _values(column))
        for name, column in sorted(columns.items(), key=_id_first)
        if name not in SHOWN_ELSEWHERE and column["type"] != "title"
    )
    return tuple(Attribute(name, found) for name, found in shown if found is not None)


def tag_columns(columns: Mapping[str, Any]) -> tuple[str, ...]:
    """What a card shows. Not the agent, which is the same for a whole view."""
    return tuple(
        name
        for name, column in sorted(columns.items())
        if column["type"] in CHOICES and name != AGENT
    )


def tags(columns: Mapping[str, Any]) -> tuple[str, ...]:
    names = tag_columns(columns)
    found = [each.text for name in names for each in _values(columns[name]) or ()]
    return tuple(found[:MAX_TAGS])
