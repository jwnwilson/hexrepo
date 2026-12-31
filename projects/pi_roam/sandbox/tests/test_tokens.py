"""The agent's token, which only reads, and the publisher's own."""

import json
import logging
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from harness.github_token import TokenError
from sandbox_github.interactor import tokens
from sandbox_github.interactor.tokens import refresh_read_token, write_token_for

READ = {
    "contents": "read",
    "pull_requests": "read",
    "checks": "read",
    "actions": "read",
    "statuses": "read",
}
WRITE = {"contents": "write", "pull_requests": "write"}


class Api:
    """Gives a new token each time, and keeps what it was asked for."""

    def __init__(self) -> None:
        self.asked: list[object] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/app/installations/2/access_tokens"
        self.asked.append(json.loads(request.content))
        token = f"made-up-{len(self.asked)}"
        body = {"token": token, "expires_at": "2026-12-31T13:00:00Z"}
        return httpx.Response(201, json=body)


def client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def token_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, app_key: str) -> Path:
    (tmp_path / "key.pem").write_text(app_key)
    path = tmp_path / "shared/github-token"
    path.parent.mkdir()
    monkeypatch.setattr(tokens, "KEY_PATH", tmp_path / "key.pem")
    monkeypatch.setattr(tokens, "TOKEN_PATH", path)
    monkeypatch.setenv("GITHUB_APP_ID", "1")
    monkeypatch.setenv("GITHUB_APP_INSTALLATION_ID", "2")
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/hexrepo")
    return path


def test_the_agents_token_only_reads(token_path: Path) -> None:
    api = Api()

    assert refresh_read_token(client(api)) == 1800

    assert api.asked == [{"repositories": ["hexrepo"], "permissions": READ}]
    assert token_path.read_text() == "made-up-1"


def test_the_write_token_never_reaches_a_file(token_path: Path) -> None:
    api = Api()
    http = client(api)
    refresh_read_token(http)

    assert [write_token_for(http), write_token_for(http)] == ["made-up-2", "made-up-3"]

    assert api.asked[1:] == [{"repositories": ["hexrepo"], "permissions": WRITE}] * 2
    assert list(token_path.parent.iterdir()) == [token_path]
    assert token_path.read_text() == "made-up-1"


def test_a_failed_refresh_keeps_the_old_token_and_tries_again_in_a_minute(
    token_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    token_path.write_text("old")

    assert refresh_read_token(client(lambda _: httpx.Response(500))) == 60

    assert token_path.read_text() == "old"
    assert "Kept the previous token. GitHub answered 500" in caplog.text


def test_a_token_that_cannot_be_saved_is_tried_again_in_a_minute(
    token_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    token_path.parent.rmdir()

    assert refresh_read_token(client(Api())) == 60

    assert "FileNotFoundError" in caplog.text
    assert "made-up-1" not in caplog.text


def test_an_unusable_key_is_never_shown(
    token_path: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    (tmp_path / "key.pem").write_text("not a key")

    with pytest.raises(TokenError, match="Cannot use the app key") as error:
        write_token_for(client(Api()))

    assert "not a key" not in str(error.value) + caplog.text


# GitHub grants every repository when the list is missing, and a comma makes two
@pytest.mark.parametrize(
    "value", [None, "", "hexrepo", "someone/", "someone/hexrepo,other", "a/b/c"]
)
def test_needs_exactly_one_repository(
    token_path: Path, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv("GITHUB_REPOSITORY")
    else:
        monkeypatch.setenv("GITHUB_REPOSITORY", value)
    api = Api()

    with pytest.raises(TokenError, match="GITHUB_REPOSITORY"):
        write_token_for(client(api))

    assert api.asked == []
