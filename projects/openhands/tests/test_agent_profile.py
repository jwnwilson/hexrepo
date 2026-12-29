import json
from collections.abc import Callable

import httpx
import pytest

from harness import agent_profile

DEFAULT = {"id": "id-default", "name": "default", "agent_kind": "openhands"}
CLAUDE = {"id": "id-claude", "name": "claude-code", "agent_kind": "acp"}


@pytest.fixture(autouse=True)
def api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCAL_BACKEND_API_KEY", "secret-key")


class FakeOpenHands:
    """Keeps profiles the way the real server does."""

    def __init__(self, *profiles: dict[str, str]) -> None:
        self.profiles = {profile["name"]: profile for profile in profiles}
        self.active = "id-default"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Session-API-Key"] == "secret-key"
        path = request.url.path.removeprefix("/api/agent-profiles")
        if request.method == "GET":
            return httpx.Response(200, json={"profiles": [*self.profiles.values()]})
        if path.endswith("/activate"):
            self.active = path.split("/")[1]
            return httpx.Response(200, json={})
        name = path.removeprefix("/")
        self.profiles[name] = {**json.loads(request.content), "id": "id-claude"}
        return httpx.Response(201, json={})


def run(handler: Callable[[httpx.Request], httpx.Response]) -> int:
    transport = httpx.MockTransport(handler)
    return agent_profile.main(httpx.Client(transport=transport, base_url="http://x"))


def test_creates_and_activates_claude_code() -> None:
    server = FakeOpenHands(DEFAULT)

    assert run(server) == 0
    assert server.active == "id-claude"
    assert server.profiles["claude-code"]["acp_server"] == "claude-code"
    assert server.profiles["claude-code"]["agent_kind"] == "acp"


def test_keeps_changes_made_to_an_existing_profile() -> None:
    server = FakeOpenHands(DEFAULT, {**CLAUDE, "acp_model": "mine"})

    assert run(server) == 0
    assert server.active == "id-claude"
    assert server.profiles["claude-code"]["acp_model"] == "mine"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, text="secret-key"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"profiles": []}),
    ],
    ids=["refused", "not-json", "profile-never-appears"],
)
def test_reports_failure_without_the_key(
    response: httpx.Response, caplog: pytest.LogCaptureFixture
) -> None:
    assert run(lambda _: response) == 1
    assert caplog.text
    assert "secret-key" not in caplog.text


def test_reports_when_openhands_is_down(caplog: pytest.LogCaptureFixture) -> None:
    def refuse(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    assert run(refuse) == 1
    assert "OpenHands" in caplog.text
