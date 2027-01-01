"""A stand-in for Notion that remembers what it is told, over HTTP."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx

from harness_helper.adaptor.notion import NotionBoard
from harness_helper.domain.models import OPENHANDS, Run, Status
from harness_helper.domain.state import State

NOW = datetime(2027, 1, 5, 9, 0, tzinfo=UTC)
VIEW = "/v1/views/view/queries"
VIEW_URL = "https://www.notion.so/tasks?v=view"
PEOPLE = {
    "ana": ("Ana", "ana@example.com"),
    "ben": ("Ben", "Ben@Example.com"),
    "sly": ("Owner", "sly@example.com"),
}


def id_of(number: int) -> str:
    return str(UUID(int=number))


def text(content: str, link: str | None = None) -> dict[str, Any]:
    return {"plain_text": content, "href": link}


def _answer(status: int, body: Any = None) -> httpx.Response:
    return httpx.Response(status, json=body or {})


def _person(user: str) -> Any:
    name, email = PEOPLE[user]
    return {"id": user, "type": "person", "name": name, "person": {"email": email}}


@dataclass(frozen=True)
class Memory:
    """What the service that takes tasks remembers."""

    is_on: bool = True
    starts: tuple[datetime, ...] = ()
    current: Run | None = None

    def is_switched_on(self) -> bool:
        return self.is_on

    def load(self) -> State:
        return State(self.current, self.starts)


class FakeNotion:
    def __init__(self) -> None:
        self.pages: dict[str, Any] = {}
        self.texts: dict[str, str] = {}
        self.comments: dict[str, list[Any]] = {}
        self.in_view: list[str] = []
        self.failures: dict[tuple[str, str], tuple[int, str]] = {}
        self.sent: list[tuple[str, str, Any]] = []
        self.has_archive = True
        self.has_closed = True  # As an option in the Status column
        # Of the other views, by ID: the tasks in it, and its data source
        self.views: dict[str, tuple[list[str], str]] = {}

    def add(
        self,
        number: int,
        status: str,
        title: str = "Fix it",
        *,
        edited: datetime = NOW,
        pull: str | None = None,
        conversation: str | None = None,
        is_in_view: bool = True,
        is_archived: bool = False,
        **columns: Any,
    ) -> str:
        """`columns` are more of them, as Notion gives them."""
        archived = {"Archived": {"type": "checkbox", "checkbox": is_archived}}
        page_id = id_of(number)
        self.pages[page_id] = {
            "id": page_id,
            "last_edited_time": edited.isoformat(),
            "url": f"https://www.notion.so/{page_id}",
            "properties": {
                "Name": {"id": "title", "type": "title", "title": [text(title)]},
                "Status": {"type": "status", "status": {"name": status}},
                "Pull request": {"type": "url", "url": pull},
                "Conversation": {"type": "url", "url": conversation},
                **(archived if self.has_archive else {}),
                **columns,
            },
        }
        self.texts[page_id] = "Do it"
        self.comments[page_id] = []
        if is_in_view:
            self.in_view.append(page_id)
        return page_id

    def say(self, page_id: str, *parts: Any, by: str = "bot", name: str = "") -> str:
        """`by` "bot" is our own connection."""
        said = self.comments[page_id]
        kind = {"type": "custom", "resolved_name": name} if name else {"type": "user"}
        comment = {
            "id": f"c{len(said) + 1}",
            "created_by": {"id": by},
            "created_time": NOW.isoformat(),
            "display_name": kind,
            "rich_text": [text(p) if isinstance(p, str) else p for p in parts],
        }
        said.append(comment)
        return str(comment["id"])

    def fail(self, method: str, path_end: str, status: int, body: str = "") -> None:
        self.failures[method, path_end] = (status, body)

    @property
    def writes(self) -> list[tuple[str, str, Any]]:
        return [
            (method, path, body)
            for method, path, body in self.sent
            if method == "PATCH" or (method == "POST" and path == "/v1/comments")
        ]

    def status_of(self, page_id: str) -> str:
        return str(self.pages[page_id]["properties"]["Status"]["status"]["name"])

    def board(self, tool: str = OPENHANDS) -> NotionBoard:
        client = httpx.Client(transport=httpx.MockTransport(self), base_url="http://x")
        return NotionBoard(client, "db", "view", tool)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        path = request.url.path
        self.sent.append((request.method, path, body))
        for (method, path_end), (status, secret) in self.failures.items():
            if request.method == method and path.endswith(path_end):
                return httpx.Response(status, text=secret)
        if path == "/v1/databases/db":
            return _answer(200, {"data_sources": [{"id": "ds"}]})
        if path == "/v1/users/me":
            return _answer(200, {"id": "bot"})
        if path == "/v1/users":
            return self._people(int(request.url.params.get("start_cursor", 0)))
        if path.startswith("/v1/users/"):
            user = path.rsplit("/", 1)[1]
            return _answer(200, _person(user)) if user in PEOPLE else _answer(404)
        if path == "/v1/data_sources/ds":
            return _answer(200, {"properties": self._schema()})
        if path.startswith("/v1/views/") and path != VIEW:
            return self._view(*path.split("/")[3:])
        if path == VIEW:
            rows = [{"id": page_id} for page_id in self.in_view]
            return _answer(200, {"id": "q", "results": rows, "has_more": False})
        if path == "/v1/data_sources/ds/query":
            return self._query(request, body)
        if path == "/v1/comments":
            return self._comments(request, body)
        page_id = path.split("/")[3]
        if page_id not in self.pages:
            return _answer(404)
        if path.endswith("/markdown"):
            return self._markdown(request.method, page_id, body)
        return self._page(request.method, page_id, body)

    def _people(self, at: int) -> httpx.Response:
        """One at a time. The first is a connection, which has no address."""
        everyone = [{"id": "bot", "type": "bot"}, *map(_person, PEOPLE)]
        answer = {
            "results": [everyone[at]],
            "has_more": at + 1 < len(everyone),
            "next_cursor": str(at + 1),
        }
        return _answer(200, answer)

    def _schema(self) -> Any:
        columns = {
            name: {"type": column["type"]}
            for page in self.pages.values()
            for name, column in page["properties"].items()
        }
        archived = {"Archived": {"type": "checkbox"}} if self.has_archive else {}
        names = [s.value for s in Status if s != Status.CLOSED or self.has_closed]
        options = {"options": [{"name": name} for name in names]}
        status = {"Status": {"type": "status", "status": options}}
        return {**columns, **archived, **status}

    def _view(self, view_id: str, *rest: str) -> httpx.Response:
        if view_id == "view":
            view = {"name": "For agents", "url": VIEW_URL, "data_source_id": "ds"}
            return _answer(200, view)
        if view_id not in self.views:
            return _answer(404)
        in_view, source = self.views[view_id]
        if rest:
            rows = [{"id": page_id} for page_id in in_view]
            return _answer(200, {"id": "q", "results": rows, "has_more": False})
        return _answer(200, {"name": "Mine", "data_source_id": source})

    def _query(self, request: httpx.Request, body: Any) -> httpx.Response:
        """One page at a time, so every list needs paging."""
        rules = body["filter"].get("and", [body["filter"]])
        asked = request.url.params.get_list("filter_properties")
        # Notion refuses a column that doesn't exist
        if not {rule["property"] for rule in rules} <= {*self._schema()}:
            return _answer(400)
        # Or a status
        asked_for = [str(rule.get("status", "")) for rule in rules]
        if not self.has_closed and any("Closed" in rule for rule in asked_for):
            return _answer(400)

        def value(page: Any, rule: Any) -> tuple[Any, Any]:
            column = page["properties"][rule["property"]]
            if "checkbox" in rule:
                return column["checkbox"], rule["checkbox"]
            return column["status"]["name"], rule["status"]

        def fits(page: Any) -> bool:
            return all(
                found == wanted.get("equals", found)
                and found != wanted.get("does_not_equal")
                for found, wanted in (value(page, rule) for rule in rules)
            )

        def only_asked(page: Any) -> Any:
            columns = {
                name: column
                for name, column in page["properties"].items()
                if name in asked or column["type"] in asked
            }
            return {**page, "properties": columns}

        (sort,) = body["sorts"]
        found = [page for page in self.pages.values() if fits(page)]
        if sort["timestamp"] == "last_edited_time":
            is_reversed = sort["direction"] == "descending"
            found.sort(key=lambda page: page["last_edited_time"], reverse=is_reversed)
        at = int(body.get("start_cursor", 0))
        has_more = at + 1 < len(found)
        return _answer(
            200,
            {
                "results": [only_asked(page) for page in found[at : at + 1]],
                "has_more": has_more,
                "next_cursor": str(at + 1),
            },
        )

    def _comments(self, request: httpx.Request, body: Any) -> httpx.Response:
        if request.method == "GET":
            said = self.comments.get(request.url.params["block_id"])
            if said is None:
                return _answer(404)
            return _answer(200, {"results": said, "has_more": False})
        name = body.get("display_name", {}).get("custom", {}).get("name", "")
        content = body.get("markdown") or body["rich_text"][0]["text"]["content"]
        self.say(body["parent"]["page_id"], content, name=name)
        return _answer(200)

    def _markdown(self, method: str, page_id: str, body: Any) -> httpx.Response:
        if method == "PATCH":
            self.texts[page_id] = body["replace_content"]["new_str"]
        answer = {
            "markdown": self.texts[page_id],
            "truncated": self.texts[page_id].endswith("[cut]"),
            "unknown_block_ids": [],
        }
        return _answer(200, answer)

    def _page(self, method: str, page_id: str, body: Any) -> httpx.Response:
        columns = self.pages[page_id]["properties"]
        status = body.get("properties", {}).get("Status", {}).get("status", {})
        if status.get("name") == "Closed" and not self.has_closed:
            return _answer(400)
        for name, value in body.get("properties", {}).items():
            if name == "title":
                columns["Name"]["title"] = [text(value["title"][0]["text"]["content"])]
            else:
                columns[name] = {**columns[name], **value}
        return _answer(200, self.pages[page_id])


__all__ = ["NOW", "VIEW_URL", "FakeNotion", "id_of", "text"]
