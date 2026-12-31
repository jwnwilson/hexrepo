"""The approver's settings, token and setup command, over HTTP."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from approver import main
from approver.main import AppSettings, Token
from approver.watch import Look
from harness.approver_setup import SLUG, SetupError, find_owner, set_up
from harness.settings import APPROVER, APPROVER_KEY_FILE
from notion_station.calls import ServiceError

APP_FOLDER = Path(__file__).parents[1] / "infra/k3s/app"
NOW = datetime(2027, 1, 5, 9, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def key() -> str:
    made = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return made.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture
def app(key: str) -> AppSettings:
    return AppSettings("12", "34", "ana", "hexrepo", key)


def client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x")


def test_asks_for_no_more_than_it_needs_and_only_when_it_ends(
    app: AppSettings, tmp_path: Path
) -> None:
    asked: list[Any] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(json.loads(request.content))
        ends = (NOW + timedelta(hours=len(asked))).isoformat()
        body = {"token": f"t{len(asked)}", "expires_at": ends}
        return httpx.Response(201, json=body)

    token = Token(tmp_path / "token")
    for minutes in (0, 49, 51):
        token.renew(app, client(answer), NOW + timedelta(minutes=minutes))

    limits = {"repositories": ["hexrepo"], "permissions": {"pull_requests": "write"}}
    assert asked == [limits, limits]
    assert token.path.read_text() == "t2"

    token.renew(replace(app, app_id="13"), client(answer), NOW)
    assert len(asked) == 3


def test_an_unusable_key_is_reported_without_showing_it(
    app: AppSettings, tmp_path: Path
) -> None:
    http = client(lambda _: httpx.Response(500))

    with pytest.raises(ServiceError) as error:
        Token(tmp_path / "t").renew(replace(app, key="secret"), http, NOW)

    assert "secret" not in str(error.value) + repr(replace(app, key="secret"))


def set_notion(settings: Path) -> None:
    (settings / "notion").mkdir()
    for name in ("NOTION_TOKEN", "NOTION_DATABASE_ID", "NOTION_VIEW_ID"):
        (settings / "notion" / name).write_text("x\n")


def test_reads_the_settings_where_the_pod_has_them(tmp_path: Path) -> None:
    pod = yaml.safe_load_all((APP_FOLDER / "approver.yaml").read_text())
    (item,) = next(pod)["spec"]["template"]["spec"]["containers"]
    folders = {m["name"]: m["mountPath"] for m in item["volumeMounts"]}
    for name in ("notion", "approver", "approver-key"):
        assert folders[name] == f"{main.SETTINGS}/{name}"

    set_notion(tmp_path)
    assert main.notion_settings(tmp_path) == main.NotionSettings("x", "x", "x")
    assert main.app_settings(tmp_path) is None
    for name in ("approver", "approver-key"):
        (tmp_path / name).mkdir()
    for name in (*APPROVER, "TASK_REPOSITORY"):
        (tmp_path / "approver" / name).write_text(name)
    (tmp_path / "approver-key" / APPROVER_KEY_FILE).write_text("key")
    expected = AppSettings(*APPROVER, "TASK_REPOSITORY", "key")
    assert main.app_settings(tmp_path) == expected


def test_keeps_what_it_knew_when_a_pass_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise it would ask the owner to approve again after every hiccup."""
    looks = {"p": Look(("u", "sha", "u"), frozenset({"c"}))}
    token = Token(tmp_path / "token")
    down = client(lambda _: httpx.Response(502))
    monkeypatch.setattr(main, "notion_client", lambda *_: down)

    assert main.run_once(looks, token, tmp_path) == looks  # Not set up
    set_notion(tmp_path)
    assert main.run_once(looks, token, tmp_path) == looks


INSTALLED = {
    "id": 34,
    "repository_selection": "selected",
    "permissions": {"contents": "write", "pull_requests": "write"},
}
ANA = {"id": "u-ana", "type": "person", "name": "Ana"}
BEN = {"id": "u-ben", "type": "person", "name": "Ben"}
ENV = "UI_HOST=a\nNOTION_TOKEN=t\nGITHUB_REPOSITORIES=hexrepo,aipet\n"


def run_setup(
    folder: Path,
    key: str,
    installed: list[Any] | None = None,
    people: list[Any] | None = None,
    owner: str = "",
) -> str:
    (folder / ".env.k3s").write_text(f"{ENV}APPROVER_APP_ID=old\n")
    (folder / "downloaded.pem").write_text(key)

    def github(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/apps/{SLUG}":
            return httpx.Response(200, json={"id": 12})
        assert request.url.path == "/app/installations"
        found = [INSTALLED] if installed is None else installed
        return httpx.Response(200, json=found)

    def notion(request: httpx.Request) -> httpx.Response:
        users = [{"id": "bot", "type": "bot"}, *([ANA] if people is None else people)]
        return httpx.Response(200, json={"results": users, "has_more": False})

    pem = folder / "downloaded.pem"
    return set_up(folder, pem, owner, client(github), lambda _: client(notion))


def test_setup_finds_and_saves_everything(tmp_path: Path, key: str) -> None:
    assert run_setup(tmp_path, key) == "Ana"

    values = dict(zip(APPROVER, ("12", "34", "u-ana"), strict=True))
    added = "".join(f"{name}={value}\n" for name, value in values.items())
    assert (tmp_path / ".env.k3s").read_text() == ENV + added
    assert (tmp_path / APPROVER_KEY_FILE).read_text() == key
    for name in (".env.k3s", APPROVER_KEY_FILE):
        assert (tmp_path / name).stat().st_mode & 0o777 == 0o600


def test_setup_lets_you_choose_between_people(tmp_path: Path, key: str) -> None:
    with pytest.raises(SetupError, match="Ana, Ben"):
        run_setup(tmp_path, key, people=[ANA, BEN])

    assert run_setup(tmp_path, key, people=[ANA, BEN], owner="Ben") == "Ben"


@pytest.mark.parametrize(
    ("installed", "message"),
    [
        ([], "Install"),
        ([{**INSTALLED, "repository_selection": "all"}], "every repository"),
        ([{**INSTALLED, "permissions": {"pull_requests": "write"}}], "contents"),
    ],
)
def test_setup_saves_nothing_if_the_app_is_not_right(
    tmp_path: Path, key: str, installed: list[Any], message: str
) -> None:
    with pytest.raises(SetupError, match=message):
        run_setup(tmp_path, key, installed)

    assert not (tmp_path / APPROVER_KEY_FILE).exists()
    assert "APPROVER_APP_ID=old" in (tmp_path / ".env.k3s").read_text()


def test_setup_reports_a_file_that_is_not_a_key(tmp_path: Path) -> None:
    with pytest.raises(SetupError, match="usable key"):
        run_setup(tmp_path, "nonsense")


def test_setup_says_what_to_allow_when_notion_hides_people() -> None:
    refused = client(lambda _: httpx.Response(403))

    with pytest.raises(SetupError, match="read user information"):
        find_owner(refused, "")
