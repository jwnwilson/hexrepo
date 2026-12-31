import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from harness import github_token
from harness.github_token import (
    InstallationToken,
    TokenError,
    build_app_jwt,
    fetch_installation_token,
    write_token,
)

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
JWT = "header.payload.signature"


@pytest.fixture(scope="module")
def private_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def private_pem(private_key: rsa.RSAPrivateKey) -> str:
    return private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def time_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow", request=request)


def test_app_jwt_allows_for_clock_drift_and_expires_within_github_limit(
    private_key: rsa.RSAPrivateKey, private_pem: str
) -> None:
    claims = jwt.decode(
        build_app_jwt("123", private_pem, NOW),
        private_key.public_key(),
        algorithms=["RS256"],
        options={"verify_exp": False, "verify_iat": False},
    )

    assert claims == {
        "iss": "123",
        "iat": int((NOW - timedelta(seconds=60)).timestamp()),
        "exp": int((NOW + timedelta(minutes=9)).timestamp()),
    }


def test_returns_token_and_expiry() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/app/installations/42/access_tokens"
        assert request.headers["Authorization"] == f"Bearer {JWT}"
        assert json.loads(request.content) == {"repositories": ["hexrepo"]}
        return httpx.Response(
            201, json={"token": "ghs_x", "expires_at": "2026-12-29T13:00:00Z"}
        )

    token = fetch_installation_token(JWT, "42", ["hexrepo"], client(respond))

    assert token == InstallationToken("ghs_x", NOW + timedelta(hours=1))
    assert "ghs_x" not in repr(token)


def test_a_token_can_have_fewer_permissions_than_the_app() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["permissions"] == {"pull_requests": "write"}
        body = {"token": "ghs_x", "expires_at": "2026-12-29T13:00:00Z"}
        return httpx.Response(201, json=body)

    http = client(respond)
    fetch_installation_token(JWT, "42", ["a"], http, {"pull_requests": "write"})


@pytest.mark.parametrize(
    "handler",
    [
        lambda _: httpx.Response(401, json={"message": JWT}),
        lambda _: httpx.Response(500),
        lambda _: httpx.Response(201, text="not json"),
        lambda _: httpx.Response(201, json={"unexpected": True}),
        time_out,
    ],
    ids=["unauthorised", "server-error", "not-json", "wrong-shape", "timeout"],
)
def test_failures_raise_without_leaking_the_jwt(
    handler: Callable[[httpx.Request], httpx.Response],
) -> None:
    with pytest.raises(TokenError) as error:
        fetch_installation_token(JWT, "42", ["hexrepo"], client(handler))

    assert JWT not in str(error.value)


def test_token_file_is_replaced_and_group_readable(tmp_path: Path) -> None:
    path = tmp_path / "github-token"
    path.write_text("old")

    write_token(InstallationToken("new", NOW), path)

    assert path.read_text() == "new"
    assert path.stat().st_mode & 0o777 == 0o640
    assert list(tmp_path.iterdir()) == [path]


@pytest.fixture
def host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, private_pem: str
) -> tuple[Path, Path]:
    key_path, token_path = tmp_path / "key.pem", tmp_path / "github-token"
    key_path.write_text(private_pem)
    token_path.write_text("old")
    monkeypatch.setattr(github_token, "KEY_PATH", key_path)
    monkeypatch.setattr(github_token, "TOKEN_PATH", token_path)
    monkeypatch.setenv("GITHUB_APP_ID", "1")
    monkeypatch.setenv("GITHUB_APP_INSTALLATION_ID", "2")
    monkeypatch.setenv("GITHUB_REPOSITORIES", "hexrepo,aipet")
    return key_path, token_path


def test_main_keeps_the_old_token_when_github_is_unreachable(
    host: tuple[Path, Path],
) -> None:
    assert github_token.main(client(time_out)) == 1
    assert host[1].read_text() == "old"


def test_main_writes_a_new_token(host: tuple[Path, Path]) -> None:
    body = {"token": "ghs_new", "expires_at": "2026-12-29T13:00:00Z"}

    assert github_token.main(client(lambda _: httpx.Response(201, json=body))) == 0
    assert host[1].read_text() == "ghs_new"


@pytest.mark.parametrize("content", [None, "not a key"])
def test_main_reports_an_unusable_app_key(
    host: tuple[Path, Path], content: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    host[0].unlink() if content is None else host[0].write_text(content)

    assert github_token.main(client(time_out)) == 1
    assert "app key" in caplog.text
    assert "not a key" not in caplog.text


def test_main_reports_missing_settings(
    host: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_APP_ID")

    assert github_token.main(client(time_out)) == 1


@pytest.mark.parametrize("value", ["", " ", ",", "hexrepo,", "jwnwilson/hexrepo"])
def test_unclear_repository_list_never_asks_for_a_token(
    host: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    value: str,
) -> None:
    # GitHub grants every repository when the list is missing
    monkeypatch.setenv("GITHUB_REPOSITORIES", value)

    def refuse(_: httpx.Request) -> httpx.Response:
        raise AssertionError("asked GitHub for a token")

    assert github_token.main(client(refuse)) == 1
    assert "GITHUB_REPOSITORIES" in caplog.text


def test_token_covers_only_the_listed_repositories(host: tuple[Path, Path]) -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            201, json={"token": "t", "expires_at": "2026-12-29T13:00:00Z"}
        )

    assert github_token.main(client(respond)) == 0
    assert json.loads(requests[0].content) == {"repositories": ["hexrepo", "aipet"]}
