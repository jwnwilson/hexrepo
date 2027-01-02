"""Reads tasks from the Notion board and reports back on them."""

import logging
from collections.abc import Iterable, Iterator
from datetime import datetime
from functools import cached_property
from itertools import islice
from typing import Any
from uuid import UUID

import httpx

from harness_helper.adaptor.http import call
from harness_helper.adaptor.notion_attributes import (
    ARCHIVED,
    CONVERSATION,
    PULL_REQUEST,
    STATUS,
    attributes,
    id_columns,
    needs_sandbox,
    owner_columns,
    owners,
    project,
    project_columns,
    sandbox_columns,
    tag_columns,
    tags,
    task_id,
)
from harness_helper.adaptor.notion_markdown import plain, safe_link, to_markdown
from harness_helper.adaptor.notion_people import People
from harness_helper.domain.errors import BadRequest, NotFound, PageGone, ViewGone
from harness_helper.domain.models import (
    MAX_TEXT,
    NOT_OPEN,
    SOMEONE,
    Comment,
    Message,
    Page,
    Part,
    Status,
    Task,
    View,
)
from harness_helper.domain.prompts import split_comment

API_URL = "https://api.notion.com"
API_VERSION = "2026-12-01"
FROM_BOARD = " (board)"  # After the name of who writes on our own task board
AGENT = "Agent"
MAX_DONE = 10  # The latest ones are enough for a task board, also of Closed
MAX_ARCHIVED = 50
MAX_CLOSED = (
    100  # One answer from Notion, and more than anybody closes between two passes
)
logger = logging.getLogger(__name__)

COLUMN_TYPES = {
    STATUS: "status",
    PULL_REQUEST: "url",
    CONVERSATION: "url",
}


def _conversation_id(link: str | None) -> str | None:
    """None if there is no link, or the owner changed it to something else."""
    conversation_id = (link or "").rstrip("/").rsplit("/", 1)[-1]
    try:
        UUID(conversation_id)
    except ValueError:
        return None
    return conversation_id


def _title(columns: Any) -> str:
    title = next(column for column in columns.values() if column["type"] == "title")
    return plain(title["title"])


def _status(columns: Any) -> str:
    status = columns[STATUS]["status"]
    return status["name"] if status else ""


def _has_archive(columns: Any) -> bool:
    return bool(columns.get(ARCHIVED, {}).get("type") == "checkbox")


def _archive_rules(columns: Any, *, is_archived: bool) -> list[Any]:
    """Notion refuses a rule about a column that doesn't exist."""
    if not _has_archive(columns):
        return []
    return [{"property": ARCHIVED, "checkbox": {"equals": is_archived}}]


def _status_rule(rule: str, status: Status) -> Any:
    return {"property": STATUS, "status": {rule: status}}


def _status_names(columns: Any) -> frozenset[str]:
    options = columns.get(STATUS, {}).get("status", {}).get("options", [])
    return frozenset(option["name"] for option in options)


def _has_closed(columns: Any) -> bool:
    """Notion refuses a rule about a status that doesn't exist. This one came later
    than the others, so an older database may not have it."""
    return Status.CLOSED in _status_names(columns)


def _page(page: Any) -> Page:
    columns = page["properties"]
    return Page(
        page_id=page["id"],
        title=_title(columns),
        status=_status(columns),
        edited_at=datetime.fromisoformat(page["last_edited_time"]),
        pull_request=safe_link(columns[PULL_REQUEST]["url"]),
        conversation=safe_link(columns[CONVERSATION]["url"]),
        link=safe_link(page.get("url")),
        is_archived=columns[ARCHIVED]["checkbox"] if _has_archive(columns) else None,
        tags=tags(columns),
        attributes=attributes(columns),
        task_id=task_id(columns),
        project=project(columns),
    )


def _task(page: Any) -> Task:
    columns = page["properties"]
    return Task(
        page_id=page["id"],
        title=_title(columns),
        status=_status(columns),
        edited_at=datetime.fromisoformat(page["last_edited_time"]),
        conversation_id=_conversation_id(columns[CONVERSATION]["url"]),
        task_id=task_id(columns),
        pull_request=columns[PULL_REQUEST]["url"],
        conversation=columns[CONVERSATION]["url"],
        project=project(columns),
        needs_sandbox=needs_sandbox(columns),
        is_archived=_has_archive(columns) and columns[ARCHIVED]["checkbox"],
        owners=owners(columns),
        link=safe_link(page.get("url")),
    )


def _signature(name: str) -> dict[str, Any]:
    return {"display_name": {"type": "custom", "custom": {"name": name}}}


def _is_deleted(page: Any) -> bool:
    return bool(page.get("in_trash") or page.get("is_archived"))


def _asked(columns: Any) -> tuple[str, ...]:
    """The columns that a card needs."""
    archived = (ARCHIVED,) if _has_archive(columns) else ()
    fixed = (STATUS, PULL_REQUEST, CONVERSATION)
    return (*fixed, *archived, *id_columns(columns), *tag_columns(columns))


class NotionBoard:
    def __init__(
        self, client: httpx.Client, database_id: str, view_id: str, tool_name: str
    ) -> None:
        self.view_id = view_id
        self._tool_name = tool_name
        self._client = client
        self._database_id = database_id
        self._view = f"/v1/views/{view_id}"
        self._people = People(self._call)

    def _call(self, method: str, path: str, **options: Any) -> Any:
        return call(self._client, "Notion", method, path, **options)

    @cached_property
    def _source_id(self) -> str:
        database = self._call("GET", f"/v1/databases/{self._database_id}")
        return str(database["data_sources"][0]["id"])

    @cached_property
    def _source(self) -> str:
        return f"/v1/data_sources/{self._source_id}"

    @cached_property
    def _our_id(self) -> str:
        return str(self._call("GET", "/v1/users/me")["id"])

    def _columns(self) -> Any:
        """Each time, because the owner can add or rename one."""
        return self._call("GET", self._source)["properties"]

    def _in_view(self) -> Iterator[str]:
        try:
            found = self._call("POST", f"{self._view}/queries", json={})
        except NotFound:
            raise ViewGone(f"Notion has no view {self.view_id}") from None
        path = f"{self._view}/queries/{found['id']}"
        while True:
            yield from (row["id"] for row in found["results"])
            if not found["has_more"]:
                return
            cursor = {"start_cursor": found["next_cursor"]}
            found = self._call("GET", path, params=cursor)

    def _query(self, rules: Any, sort: str, *columns: str) -> Iterator[Any]:
        """Latest edit first, or oldest task first."""
        direction = "descending" if sort == "last_edited_time" else "ascending"
        query = {
            "filter": rules,
            "sorts": [{"timestamp": sort, "direction": direction}],
        }
        # Notion only gives the title unless asked for more
        asked = {"filter_properties": ["title", *columns]}
        cursor: dict[str, str] = {}
        while True:
            body = {**query, **cursor}
            found = self._call("POST", f"{self._source}/query", params=asked, json=body)
            yield from found["results"]
            if not found["has_more"]:
                return
            cursor = {"start_cursor": found["next_cursor"]}

    def active(self) -> tuple[Page, ...]:
        """In any view: what an agent works on or will, or what waits for the owner."""
        return tuple(map(_page, self._open_pages(*_asked(self._columns()))))

    def _open_pages(self, *more: str) -> Iterator[Any]:
        columns = self._columns()
        rules = [
            _status_rule("does_not_equal", status)
            for status in NOT_OPEN
            if status != Status.CLOSED or _has_closed(columns)
        ]
        rules += _archive_rules(columns, is_archived=False)
        optional = (
            *id_columns(columns),
            *project_columns(columns),
            *sandbox_columns(columns),
            *owner_columns(columns),
        )
        asked = (STATUS, PULL_REQUEST, CONVERSATION, *optional, *more)
        return self._query({"and": rules}, "created_time", *asked)

    def tasks(self) -> tuple[Task, ...]:
        """Open tasks in the view, oldest first, without the archived ones. A view
        only gives page IDs."""
        in_view = frozenset(self._in_view())
        return tuple(
            _task(page) for page in self._open_pages() if page["id"] in in_view
        )

    def has_closed(self) -> bool:
        return _has_closed(self._columns())

    def closed(self) -> tuple[str, ...]:
        """The IDs of the tasks closed lately. In any view, because one may hide
        them."""
        columns = self._columns()
        if not _has_closed(columns):
            return ()
        rule = _status_rule("equals", Status.CLOSED)
        found = self._query(rule, "last_edited_time", STATUS)
        return tuple(page["id"] for page in islice(found, MAX_CLOSED))

    def in_review(self) -> tuple[Page, ...]:
        """In any view, because each agent has its own."""
        columns = self._columns()
        rules = [_status_rule("equals", Status.IN_REVIEW)]
        rules += _archive_rules(columns, is_archived=False)
        found = self._query({"and": rules}, "created_time", *_asked(columns))
        return tuple(map(_page, found))

    def pages(self, *, with_closed: bool = False) -> tuple[Page, ...]:
        """The tasks in the view, but only the Done and Closed ones edited last, and
        none that are archived."""
        in_view = frozenset(self._in_view())
        columns = self._columns()
        kept = _archive_rules(columns, is_archived=False)
        asked = _asked(columns)
        ended = (Status.DONE, *((Status.CLOSED,) if _has_closed(columns) else ()))

        def latest(status: Status) -> Iterator[Any]:
            rules = {"and": [_status_rule("equals", status), *kept]}
            found = self._query(rules, "last_edited_time", *asked)
            return islice((page for page in found if page["id"] in in_view), MAX_DONE)

        others = [_status_rule("does_not_equal", status) for status in ended]
        rest = self._query({"and": [*others, *kept]}, "created_time", *asked)
        shown = (status for status in ended if with_closed or status == Status.DONE)
        found = (
            *(page for page in rest if page["id"] in in_view),
            *(page for status in shown for page in latest(status)),
        )
        return tuple(map(_page, found))

    def archived(self) -> tuple[Page, ...]:
        """The latest ones in the view."""
        columns = self._columns()
        rules = _archive_rules(columns, is_archived=True)
        if not rules:
            return ()
        in_view = frozenset(self._in_view())
        found = self._query({"and": rules}, "last_edited_time", *_asked(columns))
        mine = (_page(page) for page in found if page["id"] in in_view)
        return tuple(islice(mine, MAX_ARCHIVED))

    @property
    def view(self) -> View:
        """Each time, because the owner can rename it."""
        view = self._call("GET", self._view)
        return View(view.get("name") or "Untitled", safe_link(view.get("url")))

    def in_view(self, view_id: str) -> "NotionBoard":
        """The same database, seen through another view."""
        return NotionBoard(self._client, self._database_id, view_id, self._tool_name)

    def offers(self, view_id: str) -> bool:
        """Whether tasks can come from this view instead."""
        other = self.in_view(view_id)
        try:
            view = self._call("GET", other._view)
            if view["data_source_id"] != self._source_id:
                return False
            next(other._in_view(), None)  # A chart, for example, can't list tasks
        except (NotFound, ViewGone, BadRequest):
            return False
        return True

    def task(self, page_id: str) -> Task:
        return _task(self._get(page_id))

    def page(self, page_id: str) -> Page:
        if page_id not in self._in_view():
            raise PageGone("The page is not in the view")
        return _page(self._get(page_id))

    def any_page(self, page_id: str) -> Page:
        """Also if it isn't in the view."""
        return _page(self._get(page_id))

    def _get(self, page_id: str) -> Any:
        try:
            page = self._call("GET", f"/v1/pages/{page_id}")
        except NotFound:
            raise PageGone("The page was deleted") from None
        if _is_deleted(page):
            raise PageGone("The page was deleted")
        return page

    def comments(self, page_id: str) -> tuple[Comment, ...]:
        """Notion leaves out resolved ones."""
        return tuple(map(self._comment, self._comments(page_id)))

    def messages(self, page_id: str) -> tuple[Message, ...]:
        """The same comments, with their writers, times and links."""
        found = tuple(self._comments(page_id))
        comments = tuple(map(self._comment, found))
        names = self.names(comments)
        return tuple(
            Message(
                id=comment["id"],
                is_ours=known.is_ours,
                author=names.get(known.id) or known.signed or AGENT,
                written_at=datetime.fromisoformat(comment["created_time"]),
                parts=tuple(
                    Part(part["plain_text"], safe_link(part.get("href")))
                    for part in comment["rich_text"]
                ),
                markdown=to_markdown(comment["rich_text"]),
            )
            for comment, known in zip(found, comments, strict=True)
        )

    def names(self, comments: Iterable[Comment]) -> dict[str, str]:
        """Who wrote each comment that isn't ours, by the comment's ID."""
        theirs = tuple(comment for comment in comments if not comment.is_ours)
        users = {comment.user_id for comment in theirs if not comment.signed}
        found = {user: self._people.name(user) for user in users}
        return {
            comment.id: comment.signed or found[comment.user_id] or SOMEONE
            for comment in theirs
        }

    def reads_names(self) -> bool:
        return self._people.is_allowed()

    def name_of_email(self, email: str) -> str:
        return self._people.name_of_email(email) or SOMEONE

    def name_of_user(self, user_id: str) -> str | None:
        return self._people.name_now(user_id)

    def email_of_user(self, user_id: str) -> str | None:
        return self._people.email_now(user_id)

    def _comments(self, page_id: str) -> Iterator[Any]:
        params = {"block_id": page_id}
        while True:
            answer = self._call("GET", "/v1/comments", params=params)
            yield from answer["results"]
            if not answer["has_more"]:
                return
            params = {**params, "start_cursor": answer["next_cursor"]}

    def _comment(self, comment: Any) -> Comment:
        name = comment.get("display_name") or {}
        user = comment["created_by"]["id"]
        # Only a connection can choose a name, so an agent can't pass as a person
        is_named = name.get("type") == "custom"
        shown = name.get("resolved_name") or ""
        is_from_board = is_named and shown.endswith(FROM_BOARD)
        return Comment(
            comment["id"],
            plain(comment["rich_text"]),
            # The approver and every tool name themselves, over any connection
            is_ours=(user == self._our_id or is_named) and not is_from_board,
            user_id=user,
            signed=shown.removesuffix(FROM_BOARD) if is_named else "",
        )

    def read(self, page_id: str) -> str | None:
        """The whole task, or None if Notion only gave part of it."""
        try:
            page = self._call("GET", f"/v1/pages/{page_id}/markdown")
        except NotFound:
            raise PageGone("The page was deleted") from None
        if page["truncated"] or page["unknown_block_ids"]:
            return None
        return str(page["markdown"]).strip()

    def update(
        self,
        page_id: str,
        status: Status,
        *,
        pull_request: str | None = None,
        conversation: str | None = None,
    ) -> None:
        links = {PULL_REQUEST: pull_request, CONVERSATION: conversation}
        properties = {
            STATUS: {"status": {"name": status}},
            **{name: {"url": url} for name, url in links.items() if url},
        }
        self._change(page_id, properties)

    def edit(
        self,
        page_id: str,
        *,
        title: str | None = None,
        status: Status | None = None,
        pull_request: str | None = None,
    ) -> None:
        link = {"url": pull_request or None}  # Notion refuses an empty one
        # "title" is the ID of that column, whatever its name
        properties: dict[str, Any] = {
            **({"title": {"title": [{"text": {"content": title}}]}} if title else {}),
            **({STATUS: {"status": {"name": status}}} if status else {}),
            **({PULL_REQUEST: link} if pull_request is not None else {}),
        }
        if properties:
            self._change(page_id, properties)

    def set_archived(self, page_id: str, is_archived: bool) -> None:
        self._change(page_id, {ARCHIVED: {"checkbox": is_archived}})

    def replace_text(self, page_id: str, text: str) -> None:
        body = {"type": "replace_content", "replace_content": {"new_str": text}}
        try:
            self._call("PATCH", f"/v1/pages/{page_id}/markdown", json=body)
        except NotFound:
            raise PageGone("The page was deleted") from None

    def _change(self, page_id: str, properties: dict[str, Any]) -> None:
        path = f"/v1/pages/{page_id}"
        try:
            self._call("PATCH", path, json={"properties": properties})
        except NotFound:
            raise PageGone("The page was deleted") from None
        except BadRequest:
            # Notion gives the same answer for a deleted page and a wrong column
            page = self._call("GET", path)
            if _is_deleted(page):
                raise PageGone("The page was deleted") from None
            raise

    def comment(self, page_id: str, text: str) -> None:
        parts = split_comment(text, MAX_TEXT)
        for number, part in enumerate(parts, start=1):
            # Shows the owner that something is missing, if Notion fails halfway
            count = f"\n\n({number} of {len(parts)})" if len(parts) > 1 else ""
            self._post_signed(page_id, {"markdown": part + count}, self._tool_name)

    def reply_from_board(self, page_id: str, text: str, author: str) -> None:
        self.comment_as(page_id, text, f"{author}{FROM_BOARD}")

    def comment_as(self, page_id: str, text: str, author: str) -> None:
        content = {"rich_text": [{"text": {"content": text}}]}
        self._post_comment(page_id, {**content, **_signature(author)})

    def _post_signed(self, page_id: str, content: dict[str, Any], author: str) -> None:
        """The name tells other tools that this isn't a reply from a person."""
        try:
            self._post_comment(page_id, {**content, **_signature(author)})
        except BadRequest as error:
            logger.warning("Notion refused a comment with a name. %s", error)
            self._post_comment(page_id, content)

    def _post_comment(self, page_id: str, content: dict[str, Any]) -> None:
        body = {"parent": {"page_id": page_id}, **content}
        self._call("POST", "/v1/comments", json=body)

    def problems(self) -> tuple[str, ...]:
        columns = self._columns()
        wrong = tuple(
            f"Add a column called {name!r} with the type {kind}"
            for name, kind in COLUMN_TYPES.items()
            if columns.get(name, {}).get("type") != kind
        )
        names = _status_names(columns)
        missing = tuple(
            f"Add {status.value!r} as an option in the Status column"
            for status in Status
            if status not in names and status != Status.CLOSED
        )
        return (*wrong, *missing, *self._view_problems())

    def _view_problems(self) -> tuple[str, ...]:
        try:
            view = self._call("GET", self._view)
        except NotFound:
            return (f"Notion has no view with the ID {self.view_id}",)
        if view["data_source_id"] != self._source_id:
            return (f"The view {self.view_id} is of a different database",)
        return ()
