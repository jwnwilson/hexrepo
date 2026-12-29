from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from harness import installation


@pytest.fixture
def project(tmp_path: Path) -> Path:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (tmp_path / "github-app.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    (tmp_path / ".env.host").write_text(
        "GITHUB_APP_ID=12\nGITHUB_APP_INSTALLATION_ID='34'\n"
    )
    return tmp_path


def run(project: Path, response: httpx.Response) -> int:
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/app/installations/34"
        return response

    client = httpx.Client(transport=httpx.MockTransport(answer))
    return installation.main([str(project)], client)


def test_prints_the_owner_and_app(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = {"account": {"login": "some-org"}, "app_id": 12}

    assert run(project, httpx.Response(200, json=body)) == 0
    assert capsys.readouterr().out == "some-org 12\n"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404),
        httpx.Response(200, json={}),
        httpx.Response(200, json={"account": {"login": "a/b"}, "app_id": 12}),
    ],
    ids=["refused", "incomplete", "not-a-login"],
)
def test_prints_no_owner_when_unsure(
    project: Path, response: httpx.Response, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(project, response) == 1
    assert capsys.readouterr().out == ""


def test_explains_a_missing_key(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "github-app.pem").unlink()

    assert run(project, httpx.Response(200)) == 1
    assert "app key" in capsys.readouterr().err
