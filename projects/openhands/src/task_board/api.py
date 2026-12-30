"""One address that answers the board's page, for requests from that page only."""

from collections.abc import Callable
from threading import Lock
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException, Request

from notion_station.board import Json

READING = ("list", "read")


def create_app(answer: Callable[[object], Json], origin: str) -> FastAPI:
    """`origin` is where OpenHands lives. A browser adds the owner's login to requests
    from any page under the same domain, sandboxes included, so the login isn't enough.
    """
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    writing = Lock()

    def check_sender(request: Request) -> None:
        kind = request.headers.get("content-type", "").partition(";")[0].strip()
        if request.headers.get("origin") != origin or kind != "application/json":
            raise HTTPException(403)

    @app.get("/board-api/health")
    def health() -> Json:
        return {}

    @app.post("/board-api/ask", dependencies=[Depends(check_sender)])
    def ask(request: Annotated[Any, Body()]) -> Json:
        if isinstance(request, dict) and request.get("do") in READING:
            return answer(request)
        # One at a time, so that a second try can see what the first one did
        with writing:
            return answer(request)

    return app
