"""Which project each task of a board belongs to."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fake_notion import NOW, FakeNotion, Memory

from harness_helper.adaptor.files import ProjectChoice
from harness_helper.domain.task_board import handle


@dataclass
class Choice:
    name: str = "Hexrepo"
    saved: list[str] = field(default_factory=list)

    def default(self) -> str:
        return self.name

    def save(self, name: str) -> None:
        self.saved.append(name)


def ask(notion: FakeNotion, choice: Choice | None, **request: Any) -> Any:
    board = notion.board()
    return handle(
        request, board, Memory(), NOW, "Pi Roam", lambda _: None, projects=choice
    )


def of(name: str | None) -> Any:
    option = {"name": name} if name else None
    return {"Project": {"type": "select", "select": option}}


def cards(answer: Any) -> dict[str, str | None]:
    found = [card for column in answer["ok"]["columns"] for card in column["cards"]]
    return {card["title"]: card.get("project") for card in found}


def test_a_task_without_a_project_counts_under_the_default() -> None:
    notion = FakeNotion()
    notion.add(1, "To Do", "pet", **of("aipet"))
    notion.add(2, "Blocked", "none", **of(None))
    notion.add(3, "Done", "small", **of("hexrepo"))
    notion.add(4, "Backlog", "later", **of("Zebra"))

    answer = ask(notion, Choice(), do="list")

    # One name for each project, because Pi Roam doesn't mind capitals either
    assert cards(answer) == {
        "pet": "aipet",
        "none": "Hexrepo",
        "small": "Hexrepo",
        "later": "Zebra",
    }
    names = ["aipet", "Hexrepo", "Zebra"]
    assert answer["ok"]["projects"] == {"default": "Hexrepo", "names": names}


@pytest.mark.parametrize(
    "column", [{}, {"Project": {"type": "rich_text", "rich_text": []}}]
)
def test_works_before_notion_has_the_column(column: Any) -> None:
    notion = FakeNotion()
    notion.add(1, "To Do", "it", **column)

    assert cards(ask(notion, Choice(), do="list")) == {"it": "Hexrepo"}
    assert [task.project for task in notion.board().tasks()] == [""]


def test_the_service_that_starts_tasks_gets_their_project() -> None:
    notion = FakeNotion()
    page = notion.add(1, "To Do", "it", **of("aipet"))

    assert [task.project for task in notion.board().tasks()] == ["aipet"]
    assert notion.board().task(page).project == "aipet"


def test_a_tool_without_projects_only_shows_the_tag() -> None:
    notion = FakeNotion()
    notion.add(1, "To Do", "it", **of("aipet"))

    answer = ask(notion, None, do="list")

    assert "projects" not in answer["ok"]
    assert answer["ok"]["columns"][1]["cards"][0]["tags"] == ["aipet"]
    assert ask(notion, None, do="project", name="x")["error"] == "invalid"


@pytest.mark.parametrize("name", ["", "   ", "x" * 101, None, 4])
def test_refuses_a_name_that_is_no_project(name: object) -> None:
    choice = Choice()

    assert ask(FakeNotion(), choice, do="project", name=name)["error"] == "invalid"
    assert choice.saved == []


@pytest.mark.parametrize("content", [b"", b" \n", b"\xff"])
def test_a_broken_choice_never_stops_the_tasks(tmp_path: Path, content: bytes) -> None:
    (tmp_path / "default-project").write_bytes(content)

    assert ProjectChoice(tmp_path, "Hexrepo").default() == "Hexrepo"
