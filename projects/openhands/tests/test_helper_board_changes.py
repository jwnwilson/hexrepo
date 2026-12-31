"""Archiving tasks and changing the view, from the task board."""

from typing import Any

import pytest
from fake_notion import NOW, VIEW_URL, FakeNotion, Memory, id_of

from harness_helper.domain.errors import StateError
from harness_helper.domain.task_board import handle


def ask(notion: FakeNotion, saved: list[str] | None = None, **request: Any) -> Any:
    chosen: list[str] = [] if saved is None else saved
    return handle(request, notion.board(), Memory(), NOW, "OpenHands", chosen.append)


def shown(answer: Any) -> list[str]:
    return [card["title"] for card in answer["cards"]]


def on_board(notion: FakeNotion) -> list[str]:
    columns = ask(notion, do="list")["ok"]["columns"]
    return [title for column in columns for title in shown(column)]


def is_archived(notion: FakeNotion, page_id: str) -> bool:
    return bool(notion.pages[page_id]["properties"]["Archived"]["checkbox"])


def test_an_archived_task_leaves_the_board_and_comes_back() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "To Do", "mine")
    notion.add(2, "To Do", "other tool", is_archived=True, is_in_view=False)
    archive: dict[str, Any] = {"do": "archive", "id": page_id}

    assert ask(notion, **archive, isArchived=True) == {"ok": {}}
    assert on_board(notion) == []
    assert shown(ask(notion, do="archived")["ok"]) == ["mine"]

    assert ask(notion, **archive, isArchived=False) == {"ok": {}}
    assert on_board(notion) == ["mine"]
    assert shown(ask(notion, do="archived")["ok"]) == []
    # Its status never changed, so it is back where it was
    assert [list(body["properties"]) for _, _, body in notion.writes] == [
        ["Archived"],
        ["Archived"],
    ]


@pytest.mark.parametrize("status", ["To Do", "Done"])
def test_agents_never_get_an_archived_task(status: str) -> None:
    notion = FakeNotion()
    notion.add(1, status, "archived", is_archived=True)
    notion.add(2, "To Do", "open")

    assert [task.title for task in notion.board().tasks()] == ["open"]
    assert on_board(notion) == ["open"]


def test_a_task_an_agent_works_on_cannot_be_archived() -> None:
    """It would leave the board, but the agent would carry on."""
    notion = FakeNotion()
    page_id = notion.add(1, "In Progress")

    task = ask(notion, do="read", id=page_id)["ok"]
    answer = ask(notion, do="archive", id=page_id, isArchived=True)

    (card,) = ask(notion, do="list")["ok"]["columns"][2]["cards"]
    assert (task["canArchive"], card["canArchive"]) == (False, False)
    assert answer["error"] == "invalid"
    assert answer["message"] == task["archiveHint"]
    assert notion.writes == []


def test_works_without_the_column_and_says_how_to_add_it() -> None:
    notion = FakeNotion()
    notion.has_archive = False
    page_id = notion.add(1, "To Do")

    task = ask(notion, do="read", id=page_id)["ok"]

    assert on_board(notion) == ["Fix it"]
    assert len(notion.board().tasks()) == 1
    assert ask(notion, do="archived") == {"ok": {"cards": []}}
    assert task["canArchive"] is False
    assert "checkbox" in task["archiveHint"]
    answer = ask(notion, do="archive", id=page_id, isArchived=True)
    assert answer["error"] == "invalid"
    assert notion.writes == []


def test_an_archived_task_can_be_read_but_not_started() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Blocked", is_archived=True)
    task = ask(notion, do="read", id=page_id)["ok"]
    change = {"id": page_id, "version": task["version"]}

    assert task["isArchived"] is True
    assert task["reply"] == {"isOpen": False, "hint": "Restore the task to reply."}
    for request in (
        {"do": "save", **change, "status": "To Do"},
        {"do": "move", "id": page_id, "from": "Blocked", "to": "To Do"},
        {"do": "reply", "id": page_id, "text": "Hi", "after": None},
    ):
        assert ask(notion, **request)["error"] == "invalid"
    assert notion.writes == []
    assert ask(notion, do="save", **change, title="New")["ok"]["isArchived"] is True


@pytest.mark.parametrize("value", [None, "yes", 1])
def test_archiving_needs_a_clear_answer(value: object) -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "To Do")

    answer = ask(notion, do="archive", id=page_id, isArchived=value)

    assert answer["error"] == "invalid"
    assert not is_archived(notion, page_id)


def test_a_page_outside_the_view_cannot_be_archived() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "To Do", is_in_view=False)

    assert ask(notion, do="archive", id=page_id, isArchived=True)["error"] == "gone"
    assert notion.writes == []


PULL = "https://github.com/o/r/pull/85"


def link_of(notion: FakeNotion, page_id: str) -> str | None:
    link: str | None = notion.pages[page_id]["properties"]["Pull request"]["url"]
    return link


def test_changes_and_removes_the_pull_request() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Blocked")
    save: dict[str, Any] = {"do": "save", "id": page_id}
    version = ask(notion, do="read", id=page_id)["ok"]["version"]

    task = ask(notion, **save, version=version, pullRequest=f" {PULL}/files ")["ok"]

    assert (task["pullRequest"], link_of(notion, page_id)) == (PULL, PULL)
    assert task["status"] == "Blocked"
    assert ask(notion, do="read", id=page_id)["ok"]["version"] == task["version"]

    task = ask(notion, **save, version=task["version"], pullRequest="")["ok"]

    assert (task["pullRequest"], link_of(notion, page_id)) == (None, None)
    assert len(notion.writes) == 2


@pytest.mark.parametrize("link", ["85", "https://github.com/o/r/issues/85", 85, "x\n"])
def test_only_takes_a_link_to_a_pull_request(link: object) -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Blocked", pull=PULL)
    version = ask(notion, do="read", id=page_id)["ok"]["version"]

    answer = ask(notion, do="save", id=page_id, version=version, pullRequest=link)

    assert answer["error"] == "invalid"
    assert link_of(notion, page_id) == PULL
    assert notion.writes == []


def test_does_not_overwrite_a_link_the_agent_just_set() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Blocked")
    version = ask(notion, do="read", id=page_id)["ok"]["version"]
    notion.pages[page_id]["properties"]["Pull request"]["url"] = PULL

    answer = ask(notion, do="save", id=page_id, version=version, pullRequest="")

    assert answer["error"] == "changed"
    assert answer["task"]["pullRequest"] == PULL
    assert link_of(notion, page_id) == PULL


def test_names_the_view_it_shows() -> None:
    assert ask(FakeNotion(), do="list")["ok"]["view"] == {
        "name": "For agents",
        "url": VIEW_URL,
    }


def link_to(view_id: str) -> str:
    return f"https://www.notion.so/me/{'a' * 32}?v={view_id.replace('-', '')}"


def test_changes_the_view() -> None:
    notion, saved = FakeNotion(), list[str]()
    notion.views[id_of(7)] = ([], "ds")

    assert ask(notion, saved, do="view", link=link_to(id_of(7))) == {"ok": {}}
    assert saved == [id_of(7)]


@pytest.mark.parametrize(
    "link",
    [
        None,
        "",
        "x" * 3000,
        "https://www.notion.so/me/tasks",
        link_to(id_of(8)),  # Doesn't exist, or isn't shared with the connection
        link_to(id_of(9)),
    ],
)
def test_refuses_a_link_to_anything_else(link: object) -> None:
    """A view of another database would hand its pages to the agents."""
    notion, saved = FakeNotion(), list[str]()
    notion.views[id_of(9)] = ([], "other-source")

    assert ask(notion, saved, do="view", link=link)["error"] == "invalid"
    assert saved == []


def test_refuses_a_view_that_lists_no_tasks() -> None:
    notion, saved = FakeNotion(), list[str]()
    notion.views[id_of(7)] = ([], "ds")
    notion.fail("POST", f"{id_of(7)}/queries", 400)

    answer = ask(notion, saved, do="view", link=link_to(id_of(7)))

    assert answer["error"] == "invalid"
    assert saved == []


def test_says_when_the_view_was_not_saved(caplog: pytest.LogCaptureFixture) -> None:
    notion = FakeNotion()
    notion.views[id_of(7)] = ([], "ds")

    def fail(_: str) -> None:
        raise StateError("Cannot save it")

    request = {"do": "view", "link": link_to(id_of(7))}
    answer = handle(request, notion.board(), Memory(), NOW, "OpenHands", fail)

    assert answer["error"] == "unavailable"
    assert "Cannot save it" in caplog.text
