import json
import logging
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
    """Moves the clock on instead of waiting."""
    waited: list[float] = []
    monkeypatch.setenv("LOCAL_BACKEND_API_KEY", KEY)
    monkeypatch.setattr("time.sleep", waited.append)
    monkeypatch.setattr("time.monotonic", lambda: sum(waited))
    return waited


def run(handler: Handler, *names: str) -> tuple[int, list[Request]]:
    seen: list[Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Session-API-Key"] == KEY
        seen.append(
            (request.method, request.url.path, json.loads(request.content or "null"))
        )
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(record), base_url="http://x")
    return canvas_app.main(names, client), seen


def test_installs_then_turns_on() -> None:
    status, seen = run(lambda _: httpx.Response(200, json={}))

    assert status == 0
    assert seen == [
        (
            "POST",
            INSTALL,
            {"source": f"{canvas_app.APPS_DIR}/chat-extras", "force": True},
        ),
        ("PATCH", TURN_ON, {"enabled": True}),
    ]


def test_installs_from_the_folder_that_a_deploy_filled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On the cluster, a deploy sends the Apps into the running pod."""
    monkeypatch.setenv("APPS_DIR", "/tmp/sent")

    status, seen = run(lambda _: httpx.Response(200, json={}), "task-board")

    assert status == 0
    assert seen[0][2]["source"] == "/tmp/sent/task-board"


@pytest.mark.parametrize("removed", [200, 404], ids=["had it", "lost it last time"])
def test_installs_while_the_backend_of_another_app_runs(removed: int) -> None:
    """OpenHands then refuses every forced install, such as when its VS Code App is on."""

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(removed)
        return httpx.Response(409 if b'"force":true' in request.content else 200)

    status, seen = run(answer)

    source = f"{canvas_app.APPS_DIR}/chat-extras"
    assert status == 0
    assert seen[1:] == [
        ("DELETE", TURN_ON, None),
        ("POST", INSTALL, {"source": source, "force": False}),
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
    assert sum(pauses) == 300
    assert len(seen) == len(pauses) + 1
    assert "OpenHands is unreachable: ConnectError" in caplog.text


def test_reports_failure_without_the_key(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="harness")

    status, seen = run(lambda _: httpx.Response(401, text=f"bad key {KEY}"))

    assert status == 1
    assert [path for _, path, _ in seen] == [INSTALL]
    assert "OpenHands answered 401" in caplog.text
    assert KEY not in caplog.text


@pytest.mark.parametrize(
    "folder", sorted((ROOT / "apps").iterdir()), ids=lambda f: f.name
)
def test_an_app_has_the_name_of_its_folder(folder: Path) -> None:
    manifest = json.loads((folder / "canvas-extension.json").read_text())

    assert manifest["name"] == folder.name


def test_a_broken_app_does_not_stop_the_next_one(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="harness")

    def answer(request: httpx.Request) -> httpx.Response:
        is_broken = b"chat-extras" in request.content
        return httpx.Response(400 if is_broken else 200, json={})

    status, seen = run(answer, "chat-extras", "task-board")

    assert status == 1
    assert [path for _, path, _ in seen] == [
        INSTALL,
        INSTALL,
        "/api/canvas-extensions/installed/task-board",
    ]
    assert "OpenHands answered 400 to chat-extras" in caplog.text
    assert "OpenHands now has the App task-board" in caplog.text


def test_waits_only_once_for_a_server_that_is_down(pauses: list[float]) -> None:
    status, _ = run(lambda _: httpx.Response(502), "chat-extras", "task-board")

    assert status == 1
    assert sum(pauses) == 300


@pytest.mark.parametrize(
    "problem",
    [
        httpx.ConnectTimeout,
        httpx.ReadTimeout,
        httpx.ReadError,
        httpx.RemoteProtocolError,
    ],
)
def test_retries_when_a_starting_server_drops_the_request(
    problem: type[httpx.TransportError],
) -> None:
    failures = [problem("starting")]

    def answer(request: httpx.Request) -> httpx.Response:
        if failures:
            raise failures.pop()
        return httpx.Response(200, json={})

    status, seen = run(answer)

    assert status == 0
    assert [method for method, _, _ in seen] == ["POST", "POST", "PATCH"]


def test_slow_answers_count_towards_the_time_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [0]
    monkeypatch.setattr("time.monotonic", lambda: clock[0])

    def time_out(request: httpx.Request) -> httpx.Response:
        clock[0] += 30
        raise httpx.ReadTimeout("slow", request=request)

    status, seen = run(time_out)

    assert status == 1
    assert len(seen) == 10
