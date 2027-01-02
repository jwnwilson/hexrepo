"""One address that answers the board's page, for requests from that page only."""

from collections.abc import Callable
from threading import Lock
from typing import Annotated, Any

from fastapi import Body, FastAPI, Header
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

from harness_helper.domain.task_board import Json, problem

READING = ("list", "read", "archived", "pulls")
MAX_BODY = 1_000_000  # Bytes. The longest text of a task fits several times
MAX_WAIT = 20.0  # Seconds, for an earlier change to finish
BUSY = "An earlier change isn't finished yet. Try again."


class SenderCheck:
    """Refuses a request before reading its body, which could fill the memory.

    A browser adds the owner's login to requests from any page under the same domain,
    sandboxes included, so having the login isn't enough.
    """

    def __init__(self, app: ASGIApp, origin: str) -> None:
        self._app = app
        self._origin = origin

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        is_change = scope["type"] == "http" and scope["method"] != "GET"
        if is_change and (status := self._refusal(Headers(scope=scope))):
            await Response(status_code=status)(scope, receive, send)
            return
        await self._app(scope, receive, send)

    def _refusal(self, headers: Headers) -> int | None:
        kind = headers.get("content-type", "").partition(";")[0].strip()
        if headers.get("origin") != self._origin or kind != "application/json":
            return 403
        length = headers.get("content-length", "")
        if not length.isdecimal():
            return 411
        return 413 if int(length) > MAX_BODY else None


def create_app(
    answer: Callable[[object, str], Json], origin: str, max_wait: float = MAX_WAIT
) -> FastAPI:
    """`answer` gets the request, and the address of who is logged in. `origin` is
    where OpenHands lives."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SenderCheck, origin=origin)
    writing = Lock()

    # Async, so that it needs none of the threads that wait for Notion
    @app.get("/board-api/health")
    async def health() -> Json:
        return {}

    @app.post("/board-api/ask")
    def ask(
        request: Annotated[Any, Body()],
        # From the login in front, which replaces one that a browser sends
        x_forwarded_email: Annotated[str, Header()] = "",
    ) -> Json:
        if isinstance(request, dict) and request.get("do") in READING:
            return answer(request, x_forwarded_email)
        # One at a time, so that a second try can see what the first one did
        if not writing.acquire(timeout=max_wait):
            return problem("unavailable", BUSY)
        try:
            return answer(request, x_forwarded_email)
        finally:
            writing.release()

    return app
