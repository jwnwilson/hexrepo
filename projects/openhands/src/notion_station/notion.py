"""Reads tasks from the Notion board and reports back on them."""

from enum import StrEnum
from functools import cached_property
from typing import Any

import httpx

from notion_station.calls import BadRequest, NotFound, ServiceError, call
from notion_station.rules import Task

API_URL = "https://api.notion.com"
API_VERSION = "2026-12-01"
MAX_TEXT = 2000  # Notion refuses longer text
STATUS = "Status"
PULL_REQUEST = "Pull request"
CONVERSATION = "Conversation"
COLUMN_TYPES = {STATUS: "status", PULL_REQUEST: "url", CONVERSATION: "url"}


class Status(StrEnum):
    READY = "Ready"
    BUILDING = "Building"
    READY_FOR_YOU = "Ready for you"
    BLOCKED = "Blocked"


class PageGone(ServiceError):
    """Someone deleted or archived the task."""


def _title(page: Any) -> str:
    column = next(p for p in page["properties"].values() if p["type"] == "title")
    return "".join(part["plain_text"] for part in column["title"]).strip()


class Board:
    def __init__(self, client: httpx.Client, database_id: str) -> None:
        self._client = client
        self._database_id = database_id

    def _call(self, method: str, path: str, **options: Any) -> Any:
        return call(self._client, "Notion", method, path, **options)

    @cached_property
    def _source(self) -> str:
        database = self._call("GET", f"/v1/databases/{self._database_id}")
        return f"/v1/data_sources/{database['data_sources'][0]['id']}"

    def ready_tasks(self) -> tuple[Task, ...]:
        """Oldest first."""
        found = self._call(
            "POST",
            f"{self._source}/query",
            params={"filter_properties": "title"},
            json={
                "filter": {"property": STATUS, "status": {"equals": Status.READY}},
                "sorts": [{"timestamp": "created_time", "direction": "ascending"}],
            },
        )
        return tuple(Task(page["id"], _title(page)) for page in found["results"])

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
        path = f"/v1/pages/{page_id}"
        try:
            self._call("PATCH", path, json={"properties": properties})
        except NotFound:
            raise PageGone("The page was deleted") from None
        except BadRequest:
            # Notion gives the same answer for a deleted page and a wrong column
            page = self._call("GET", path)
            if page.get("in_trash") or page.get("is_archived"):
                raise PageGone("The page was deleted") from None
            raise

    def comment(self, page_id: str, text: str) -> None:
        content = [{"type": "text", "text": {"content": text[:MAX_TEXT]}}]
        body = {"parent": {"page_id": page_id}, "rich_text": content}
        self._call("POST", "/v1/comments", json=body)

    def problems(self) -> tuple[str, ...]:
        columns = self._call("GET", self._source)["properties"]
        wrong = tuple(
            f"Add a column called {name!r} with the type {kind}"
            for name, kind in COLUMN_TYPES.items()
            if columns.get(name, {}).get("type") != kind
        )
        options = columns.get(STATUS, {}).get("status", {}).get("options", [])
        names = {option["name"] for option in options}
        missing = tuple(
            f"Add {status.value!r} as an option in the Status column"
            for status in Status
            if status not in names
        )
        return (*wrong, *missing)
