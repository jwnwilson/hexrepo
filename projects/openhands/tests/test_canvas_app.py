import json
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from harness import canvas_app

KEY = "example-backend-key-0123456789abcdef"
INSTALL = "/api/canvas-extensions/install"
TURN_ON = "/api/canvas-extensions/installed/chat-extras"
ROOT = Path(__file__).parents[1]

Handler = Callable[[httpx.Request], httpx.Response]
Request = tuple[str, str, Any]


@pytest.fixture(autouse=True)
def pauses(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waited: list[float] = []
    monkeypatch.setenv("LOCAL_BACKEND_API_KEY", KEY)
    monkeypatch.setattr("time.sleep", waited.append)
    return waited


def run(handler: Handler) -> tuple[int, list[Request]]:
    seen: list[Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Session-API-Key"] == KEY
        seen.append((request.method, request.url.path, json.loads(request.content)))
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(record), base_url="http://x")
    return canvas_app.main(client), seen


def test_installs_then_turns_on() -> None:
    status, seen = run(lambda _: httpx.Response(200, json={}))

    assert status == 0
    assert seen == [
        ("POST", INSTALL, {"source": canvas_app.APP_DIR, "force": True}),
        ("PATCH", TURN_ON, {"enabled": True}),
    ]


def test_waits_for_openhands_to_start(pauses: list[float]) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    first: list[Handler] = [refuse, lambda _: httpx.Response(502)]

    def answer(request: httpx.Request) -> httpx.Response:
        return first.pop(0)(request) if first else httpx.Response(200, json={})

    status, seen = run(answer)

    assert status == 0
    assert [method for method, _, _ in seen] == ["POST", "POST", "POST", "PATCH"]
    assert pauses == [2, 2]


def test_gives_up_in_the_end(
    pauses: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    status, seen = run(refuse)

    assert status == 1
    assert len(seen) == 150
    assert pauses == [2] * 149
    assert "OpenHands is unreachable: ConnectError" in caplog.text


def test_reports_failure_without_the_key(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="harness")

    status, seen = run(lambda _: httpx.Response(401, text=f"bad key {KEY}"))

    assert status == 1
    assert [path for _, path, _ in seen] == [INSTALL]
    assert "OpenHands answered 401" in caplog.text
    assert KEY not in caplog.text


def test_the_name_matches_the_app() -> None:
    manifest = json.loads((ROOT / "apps/chat-extras/canvas-extension.json").read_text())

    assert manifest["name"] == canvas_app.NAME
    assert re.fullmatch(rf"/opt/harness/apps/{canvas_app.NAME}", canvas_app.APP_DIR)
