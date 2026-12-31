"""What a task board shows and may change, for every tool."""

import logging
from datetime import timedelta
from typing import Any

import helper_world
import pytest
from fake_notion import NOW, FakeNotion, Memory, id_of, text

from harness_helper.domain.approvals import approved
from harness_helper.domain.errors import StateError
from harness_helper.domain.models import Run
from harness_helper.domain.rules import MAX_TASKS_PER_DAY
from harness_helper.domain.state import State
from harness_helper.domain.task_board import handle

PULL = "https://github.com/o/r/pull/101"
ON = Memory()
FULL = (NOW,) * MAX_TASKS_PER_DAY
SESSION = "https://roam.example.com/session/1"


def ask(notion: FakeNotion, memory: Memory = ON, **request: Any) -> Any:
    board = notion.board()
    return handle(request, board, memory, NOW, "Pi Roam", lambda _: None)


def opened(notion: FakeNotion, page_id: str) -> Any:
    return ask(notion, do="read", id=page_id)["ok"]


def test_puts_every_status_in_its_column() -> None:
    notion = FakeNotion()
    old = NOW - timedelta(days=1)
    notion.add(1, "In Review", "review", edited=old)
    notion.add(2, "Blocked", "blocked")
    notion.add(3, "In Progress", "progress")
    notion.add(4, "To Do", "later")
    notion.add(5, "To Do", "sooner", edited=old)
    notion.add(6, "Backlog", "idea")
    notion.add(7, "Done", "done")
    notion.add(8, "Paused", "odd")
    notion.add(9, "To Do", "", edited=NOW)
    notion.add(10, "To Do", "other tool", is_in_view=False)

    answer = ask(notion, do="list")["ok"]

    assert [
        (column["title"], column["drop"], [card["title"] for card in column["cards"]])
        for column in answer["columns"]
    ] == [
        ("Backlog", "Backlog", ["idea"]),
        ("To Do", "To Do", ["sooner", "later", "(no title)"]),
        ("In Progress", None, ["progress"]),
        ("Needs you", None, ["blocked", "review", "odd"]),
        ("Done", "Done", ["done"]),
    ]


def test_shows_only_the_latest_done_tasks_of_the_view() -> None:
    notion = FakeNotion()
    for number in range(1, 13):
        edited = NOW + timedelta(hours=number)
        notion.add(number, "Done", str(number), edited=edited)
    for number in range(20, 25):
        edited = NOW + timedelta(days=9)
        notion.add(number, "Done", "other", edited=edited, is_in_view=False)

    done = ask(notion, do="list")["ok"]["columns"][-1]["cards"]

    assert [card["title"] for card in done] == [str(n) for n in range(12, 2, -1)]


@pytest.mark.parametrize(
    ("status", "minutes", "pull", "note"),
    [
        ("Blocked", 0, None, "Question"),
        ("In Review", 0, PULL, "PR ready #101"),
        ("In Review", 0, None, "Ready"),
        ("In Progress", 59, None, "59 min"),
        ("In Progress", 60, None, "1 h"),
        ("In Progress", -1, None, "0 min"),
        ("To Do", 5, None, ""),
        ("Paused", 0, None, "Paused"),
    ],
)
def test_notes_say_what_the_owner_needs(
    status: str, minutes: int, pull: str | None, note: str
) -> None:
    notion = FakeNotion()
    notion.add(1, status, edited=NOW - timedelta(minutes=minutes), pull=pull)

    columns = ask(notion, do="list")["ok"]["columns"]

    (card,) = (card for column in columns for card in column["cards"])
    assert card["note"] == note


@pytest.mark.parametrize("is_on", [True, False])
def test_says_when_the_service_is_paused(is_on: bool) -> None:
    answer = ask(FakeNotion(), Memory(is_on), do="list")["ok"]

    assert answer["isOn"] is is_on
    assert bool(answer["notice"]) is not is_on


@pytest.mark.parametrize(
    ("memory", "is_full"),
    [
        (Memory(starts=FULL), True),
        (Memory(starts=FULL[1:]), False),
        (Memory(starts=tuple(NOW - timedelta(days=1) for _ in FULL)), False),
        (Memory(is_on=False, starts=FULL), False),  # Being paused matters more
    ],
)
def test_says_when_the_daily_limit_holds_a_task_back(
    memory: Memory, is_full: bool
) -> None:
    notion = FakeNotion()
    for number, status in enumerate(("To Do", "Backlog", "Done"), 1):
        notion.add(number, status, status)

    answer = ask(notion, memory, do="list")["ok"]

    cards = [card for column in answer["columns"] for card in column["cards"]]
    noted = {card["title"] for card in cards if "midnight UTC" in card["note"]}
    assert noted == ({"To Do"} if is_full else set())
    assert (f"limit of {MAX_TASKS_PER_DAY}" in answer["notice"]) is is_full


def test_does_not_hold_back_the_last_task_while_it_starts() -> None:
    """It counts before Notion says In Progress, which can fail for a while."""
    notion = FakeNotion()
    last = notion.add(1, "To Do", "Last")
    current = Run(last, "Last", "c", NOW, is_launched=False)

    answer = ask(notion, Memory(starts=FULL, current=current), do="list")["ok"]

    assert answer["notice"] == ""
    assert answer["columns"][1]["cards"][0]["note"] == ""


def test_the_limit_is_no_news_while_nothing_waits() -> None:
    assert ask(FakeNotion(), Memory(starts=FULL), do="list")["ok"]["notice"] == ""


def test_shows_the_tasks_even_if_the_limit_is_unknown(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Damaged(Memory):
        def load(self) -> State:
            raise StateError("Cannot read it")

    notion = FakeNotion()
    notion.add(1, "To Do", "Waits")

    answer = ask(notion, Damaged(), do="list")["ok"]

    assert [card["note"] for card in answer["columns"][1]["cards"]] == [""]
    assert "Cannot read it" in caplog.text


def test_opens_a_task_with_its_messages() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "In Review", pull=PULL, conversation=SESSION)
    notion.say(page_id, "Done. ", text("screenshot", "https://img.example.com/1"))
    notion.say(page_id, "Nice", by="ana")
    notion.say(page_id, "Use blue", name="Ben (board)")
    notion.say(page_id, "Hm", by="a-guest-who-left")
    notion.say(page_id, "Not approved yet", name="Approvals")

    task = opened(notion, page_id)

    said = [(message["author"], message["isAgent"]) for message in task["messages"]]
    assert said == [
        ("Agent", True),
        ("Ana", False),
        ("Ben", False),
        ("Someone", False),
        ("Approvals", True),
    ]
    assert task["messages"][0]["parts"] == [
        {"text": "Done. ", "link": None},
        {"text": "screenshot", "link": "https://img.example.com/1"},
    ]
    assert (
        task["messages"][0]["text"] == "Done. [screenshot](<https://img.example.com/1>)"
    )
    assert (task["pullRequest"], task["conversation"]) == (PULL, SESSION)
    assert (task["title"], task["text"], task["status"]) == (
        "Fix it",
        "Do it",
        "In Review",
    )


def test_drops_links_that_are_not_https() -> None:
    notion = FakeNotion()
    bad = "javascript:alert(1)"
    page_id = notion.add(1, "In Review", pull=bad, conversation=bad)
    notion.say(page_id, text("click", bad))

    task = opened(notion, page_id)

    assert (task["pullRequest"], task["conversation"]) == (None, None)
    assert task["messages"][0]["parts"] == [{"text": "click", "link": None}]


@pytest.mark.parametrize(
    "request_body",
    [
        {"do": "read"},
        {"do": "save", "version": "v", "title": "Mine"},
        {"do": "move", "from": "To Do", "to": "Done"},
        {"do": "reply", "text": "Hi", "after": None},
    ],
)
def test_never_touches_a_page_outside_the_view(request_body: dict[str, Any]) -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "To Do", is_in_view=False)

    answer = ask(notion, **request_body, id=page_id)

    assert answer["error"] == "gone"
    assert "Pi Roam view" in answer["message"]
    assert not [path for _, path, _ in notion.sent if page_id in path]
    assert notion.writes == []


def test_saves_only_what_changed() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Backlog")
    task = opened(notion, page_id)

    answer = ask(
        notion,
        do="save",
        id=page_id,
        version=task["version"],
        title="New",
        text="Do it",
    )

    assert [path for _, path, _ in notion.writes] == [f"/v1/pages/{page_id}"]
    assert answer["ok"]["title"] == "New"
    assert answer["ok"] == opened(notion, page_id)


def test_writes_the_text_before_the_status() -> None:
    """Or an agent could start on the old text."""
    notion = FakeNotion()
    page_id = notion.add(1, "Backlog")
    version = opened(notion, page_id)["version"]

    ask(notion, do="save", id=page_id, version=version, text="Do more", status="To Do")

    assert [path for _, path, _ in notion.writes] == [
        f"/v1/pages/{page_id}/markdown",
        f"/v1/pages/{page_id}",
    ]
    assert (notion.texts[page_id], notion.status_of(page_id)) == ("Do more", "To Do")


@pytest.mark.parametrize("changed", ["title", "text", "status"])
def test_refuses_to_overwrite_a_newer_version(changed: str) -> None:
    """Notion's edit time stays the same within a minute, as here."""
    notion = FakeNotion()
    page_id = notion.add(1, "Backlog")
    version = opened(notion, page_id)["version"]
    if changed == "text":
        notion.texts[page_id] = "Theirs"
    else:
        title = "Theirs" if changed == "title" else "Fix it"
        notion.in_view.clear()
        notion.add(1, "Blocked" if changed == "status" else "Backlog", title)

    answer = ask(notion, do="save", id=page_id, version=version, title="Mine")

    assert answer["error"] == "changed"
    assert answer["task"]["version"] != version
    assert notion.writes == []


def test_does_not_replace_a_text_it_only_saw_part_of() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Backlog")
    notion.texts[page_id] = "Long [cut]"
    task = opened(notion, page_id)

    answer = ask(notion, do="save", id=page_id, version=task["version"], text="Short")

    assert (task["text"], task["readOnlyText"]) == (None, None)
    assert answer["error"] == "invalid"
    assert notion.writes == []


def test_a_text_with_a_file_in_notion_stays_as_it_is() -> None:
    # Its address changes each time, and would stop working if it was written back
    notion = FakeNotion()
    page_id = notion.add(1, "Backlog")
    notion.texts[page_id] = "![](https://files.example/a.png?X-Amz-Signature=1)"
    task = opened(notion, page_id)
    notion.texts[page_id] = "![](https://files.example/a.png?X-Amz-Signature=2)"
    save = {"do": "save", "id": page_id, "version": task["version"]}

    assert task["text"] is None
    assert "X-Amz-Signature=1" in task["readOnlyText"]
    assert ask(notion, **save, text="Mine")["error"] == "invalid"
    assert ask(notion, **save, title="Mine")["ok"]["title"] == "Mine"


def test_a_task_deleted_while_saving_is_gone() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Backlog")
    version = opened(notion, page_id)["version"]
    notion.fail("PATCH", "/markdown", 404)

    answer = ask(notion, do="save", id=page_id, version=version, text="x")

    assert answer["error"] == "gone"


def test_a_text_notion_refuses_is_not_an_outage() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Backlog")
    version = opened(notion, page_id)["version"]
    notion.fail("PATCH", "/markdown", 400)

    answer = ask(notion, do="save", id=page_id, version=version, text="x")

    assert answer["error"] == "refused"


@pytest.mark.parametrize("status", ["In Progress", "Blocked", "Nonsense"])
def test_refuses_statuses_the_service_owns(status: str) -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "To Do")
    version = opened(notion, page_id)["version"]

    saved = ask(notion, do="save", id=page_id, version=version, status=status)
    move: dict[str, Any] = {"from": "To Do", "to": status}
    moved = ask(notion, do="move", id=page_id, **move)

    assert (saved["error"], moved["error"]) == ("invalid", "invalid")
    assert notion.writes == []


def test_moves_a_card_unless_it_already_moved() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Backlog")
    move: dict[str, Any] = {
        "do": "move",
        "id": page_id,
        "from": "Backlog",
        "to": "To Do",
    }

    assert ask(notion, **move) == {"ok": {}}
    assert notion.status_of(page_id) == "To Do"
    refusal = ask(notion, **move)
    assert refusal["error"] == "changed"
    assert "wasn't moved" in refusal["message"]
    assert len(notion.writes) == 1


@pytest.mark.parametrize(
    ("status", "statuses"),
    [
        ("Blocked", ["Blocked", "Backlog", "To Do", "In Review", "Done"]),
        ("To Do", ["To Do", "Backlog", "In Review", "Done"]),
    ],
)
def test_offers_only_statuses_the_owner_may_set(
    status: str, statuses: list[str]
) -> None:
    notion = FakeNotion()

    assert opened(notion, notion.add(1, status))["statuses"] == statuses


def test_still_opens_a_task_when_it_may_not_read_names() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "In Review")
    notion.say(page_id, "Nice", by="ana")
    notion.say(page_id, "Really", by="ana")
    assert notion.board().reads_names()
    notion.fail("GET", "/v1/users/ana", 403)
    notion.fail("GET", "/v1/users", 403)

    task = opened(notion, page_id)

    assert not notion.board().reads_names()
    assert [message["author"] for message in task["messages"]] == ["Someone"] * 2
    asked = [path for _, path, _ in notion.sent if path == "/v1/users/ana"]
    assert len(asked) == 1


def test_a_reply_that_arrived_is_not_posted_again() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Blocked")
    question = notion.say(page_id, "Which one?")
    reply: dict[str, Any] = {
        "do": "reply",
        "id": page_id,
        "text": " Blue ",
        "after": question,
    }

    first = ask(notion, **reply)["ok"]["messages"]
    second = ask(notion, **reply)["ok"]["messages"]

    assert first == second
    assert [message["author"] for message in first] == ["Agent", "Owner"]
    assert first[-1]["parts"] == [{"text": "Blue", "link": None}]

    # The same words later on are a new reply
    ask(notion, **{**reply, "after": first[-1]["id"]})
    assert len(notion.comments[page_id]) == 3


def test_a_reply_after_a_deleted_message_is_still_posted_once() -> None:
    notion = FakeNotion()
    page_id = notion.add(1, "Blocked")
    reply: dict[str, Any] = {
        "do": "reply",
        "id": page_id,
        "text": "Blue",
        "after": "deleted",
    }

    ask(notion, **reply)
    ask(notion, **reply)

    assert len(notion.comments[page_id]) == 1


@pytest.mark.parametrize("status", ["Backlog", "Done", "Paused"])
def test_cannot_reply_when_no_agent_would_read_it(status: str) -> None:
    notion = FakeNotion()
    page_id = notion.add(1, status)

    assert opened(notion, page_id)["reply"]["isOpen"] is False
    answer = ask(notion, do="reply", id=page_id, text="Hi", after=None)

    assert answer["error"] == "invalid"
    assert notion.writes == []


def in_review(notion: FakeNotion) -> dict[str, Any]:
    """What the button asks for."""
    page_id = notion.add(1, "In Review", pull=PULL)
    version = opened(notion, page_id)["version"]
    return {"do": "approve", "id": page_id, "version": version, "after": None}


def test_approves_as_the_owner_and_only_once() -> None:
    notion = FakeNotion()
    request = in_review(notion)
    assert opened(notion, request["id"])["approve"]["isOpen"] is True

    first = ask(notion, **request)["ok"]
    ask(notion, **request)

    assert first["approve"]["isOpen"] is False
    (comment,) = notion.comments[request["id"]]
    assert comment["rich_text"][0]["plain_text"] == "approve"
    assert comment["display_name"]["resolved_name"] == "Owner (board)"


def test_an_old_page_can_not_approve_again_without_the_answer() -> None:
    """Such as that the code changed since, which the owner has to look at."""
    notion = FakeNotion()
    request = in_review(notion)
    ask(notion, **request)
    answer = notion.say(request["id"], "Not approved yet.", name="Approvals")

    refused = ask(notion, **request)

    assert refused["error"] == "changed"
    assert refused["task"]["messages"][-1]["id"] == answer
    assert refused["task"]["approve"]["isOpen"] is True
    assert len(notion.comments[request["id"]]) == 2

    ask(notion, **{**request, "after": answer})
    assert len(notion.comments[request["id"]]) == 3


def test_a_recorded_approval_can_be_given_again_for_newer_code() -> None:
    """The board doesn't ask GitHub, so it can't know whether there is any."""
    notion = FakeNotion()
    request = in_review(notion)

    notion.say(request["id"], approved(helper_world.PULL), name="Approvals")

    approve = opened(notion, request["id"])["approve"]
    assert approve["isOpen"] is True
    assert approve["hint"].startswith("Approved.")


def test_does_not_approve_another_link_than_the_one_shown() -> None:
    notion = FakeNotion()
    request = in_review(notion)
    link = {"type": "url", "url": "https://github.com/o/r/pull/102"}
    notion.pages[request["id"]]["properties"]["Pull request"] = link

    answer = ask(notion, **request)

    assert answer["error"] == "changed"
    assert "wasn't approved" in answer["message"]
    assert notion.writes == []


@pytest.mark.parametrize(
    ("status", "pull", "is_archived"),
    [("Blocked", PULL, False), ("In Review", None, False), ("In Review", PULL, True)],
)
def test_can_only_approve_a_pull_request_in_review(
    status: str, pull: str | None, is_archived: bool
) -> None:
    notion = FakeNotion()
    page_id = notion.add(1, status, pull=pull, is_archived=is_archived)
    task = opened(notion, page_id)

    answer = ask(notion, do="approve", id=page_id, version=task["version"], after=None)

    assert task["approve"]["isOpen"] is False
    assert answer["error"] == "invalid"
    assert notion.writes == []


@pytest.mark.parametrize(
    "request_body",
    [
        None,
        [],
        {"do": "approve", "id": id_of(1)},
        {"do": "delete", "id": id_of(1)},
        {"do": ["list"]},
        {"do": "read", "id": "../users/me"},
        {"do": "read"},
        {"do": "save", "id": id_of(1), "title": "No version"},
        {"do": "save", "id": id_of(1), "version": "v", "title": "x" * 201},
        {"do": "save", "id": id_of(1), "version": "v", "title": "  "},
        {"do": "save", "id": id_of(1), "version": "v", "text": "x" * 50_001},
        {"do": "move", "id": id_of(1), "to": "Done"},
        {"do": "reply", "id": id_of(1), "text": "  ", "after": None},
        {"do": "reply", "id": id_of(1), "text": "x" * 1901, "after": None},
        {"do": "reply", "id": id_of(1), "text": "Hi", "after": 3},
    ],
)
def test_refuses_bad_requests(request_body: object) -> None:
    notion = FakeNotion()
    notion.add(1, "To Do")

    answer = handle(request_body, notion.board(), ON, NOW, "Pi Roam", lambda _: None)

    assert answer["error"] == "invalid"
    assert notion.sent == []


@pytest.mark.parametrize("status", [500, 200])
def test_errors_say_nothing_about_notions_answer(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    notion = FakeNotion()
    notion.fail("POST", "/queries", status, '{"secret": "ntn_123"}')

    answer = ask(notion, do="list")

    assert answer == {
        "error": "unavailable",
        "message": "Notion can't be reached. Try again.",
    }
    assert "ntn_123" not in caplog.text


def test_shows_the_tasks_other_columns() -> None:
    notion = FakeNotion()
    priority = {"type": "select", "select": {"name": "High"}}
    docs = {"type": "url", "url": "https://example.com/docs"}
    page_id = notion.add(1, "Backlog", Priority=priority, Docs=docs)

    task = opened(notion, page_id)
    (card,) = ask(notion, do="list")["ok"]["columns"][0]["cards"]

    assert card["tags"] == ["High"]
    assert task["notionUrl"] == f"https://www.notion.so/{page_id}"
    assert task["attributes"] == [
        {
            "name": "Docs",
            "values": [
                {
                    "text": "https://example.com/docs",
                    "link": "https://example.com/docs",
                    "isTag": False,
                }
            ],
        },
        {
            "name": "Priority",
            "values": [{"text": "High", "link": None, "isTag": True}],
        },
    ]


def test_a_card_shows_the_tasks_id() -> None:
    notion = FakeNotion()
    notion.add(1, "Backlog")
    (card,) = ask(notion, do="list")["ok"]["columns"][0]["cards"]
    assert card["taskId"] == ""  # Without the column, or for an old task

    number = {"type": "unique_id", "unique_id": {"prefix": "HEX", "number": 7}}
    notion.add(2, "To Do", Number=number)
    (card,) = ask(notion, do="list")["ok"]["columns"][1]["cards"]
    assert card["taskId"] == "HEX-7"
