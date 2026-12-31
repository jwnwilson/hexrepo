"""The approver's settings, token and setup command, over HTTP."""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from helper_world import PULL

from harness.settings import APPROVER, APPROVER_KEY_FILE
from harness_helper.adaptor import files
from harness_helper.adaptor.files import FileLooks
from harness_helper.adaptor.github import APPROVER_SLUG
from harness_helper.adaptor.github_approver import (
    ApproverSettings,
    GitHubApprover,
    read_settings,
)
from harness_helper.domain.errors import Refused, ServiceError, StateError
from harness_helper.domain.models import Look
from harness_helper.interactor.approver_setup import (
    Choices,
    SetupError,
    find_owner,
    set_up,
)


@pytest.fixture(scope="module")
def key() -> str:
    made = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return made.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x")


def approver(key: str, handler: Callable[[httpx.Request], httpx.Response]) -> Any:
    settings = ApproverSettings("12", "34", "ana", "hexrepo", key)
    return GitHubApprover(client(handler), settings, lambda: "me/hexrepo")


def test_approves_one_commit_with_a_token_that_can_do_no_more(key: str) -> None:
    asked: list[tuple[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append((request.url.path, json.loads(request.content)))
        if request.url.path.endswith("/reviews"):
            assert request.headers["Authorization"] == "Bearer t"
            return httpx.Response(200, json={})
        body = {"token": "t", "expires_at": "2027-01-05T10:00:00Z"}
        return httpx.Response(201, json=body)

    approver(key, answer).approve(PULL, "Because")

    limits = {"repositories": ["hexrepo"], "permissions": {"pull_requests": "write"}}
    review = {"commit_id": "sha-1", "event": "APPROVE", "body": "Because"}
    assert asked == [
        ("/app/installations/34/access_tokens", limits),
        ("/repos/me/hexrepo/pulls/9/reviews", review),
    ]


@pytest.mark.parametrize(("minutes", "tokens"), [(60, 1), (4, 2)])
def test_uses_a_token_again_until_shortly_before_it_ends(
    key: str, minutes: int, tokens: int
) -> None:
    asked: list[str] = []
    end = (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat()

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(201, json={"token": "t", "expires_at": end})

    app = approver(key, answer)

    assert (app.token(), app.token()) == ("t", "t")
    assert len(asked) == tokens


@pytest.mark.parametrize(
    ("status", "error"), [(401, Refused), (404, Refused), (502, ServiceError)]
)
def test_only_gives_up_when_trying_again_would_not_help(
    key: str, status: int, error: type[Exception]
) -> None:
    with pytest.raises(ServiceError) as raised:
        approver(key, lambda _: httpx.Response(status)).approve(PULL, "")

    assert type(raised.value) is error


@pytest.mark.parametrize("header", ["retry-after", "x-ratelimit-remaining"])
def test_tries_again_after_too_many_requests(key: str, header: str) -> None:
    """GitHub answers 403 for those too."""
    busy = httpx.Response(403, headers={header: "0"})

    with pytest.raises(ServiceError) as raised:
        approver(key, lambda _: busy).approve(PULL, "")

    assert type(raised.value) is ServiceError


def test_an_unusable_key_is_reported_without_showing_it() -> None:
    broken = approver("secret", lambda _: httpx.Response(500))

    with pytest.raises(Refused) as error:
        broken.verify()

    assert "secret" not in str(error.value)
    assert "secret" not in repr(ApproverSettings("1", "2", "3", "4", "secret"))


def set_up_folder(folder: Path, key: str) -> None:
    for name in ("settings", "key"):
        (folder / name).mkdir(parents=True)
    for name in (*APPROVER, "TASK_REPOSITORY"):
        (folder / "settings" / name).write_text(f"{name}\n")
    (folder / "key" / APPROVER_KEY_FILE).write_text(key)


def test_reads_the_settings_where_the_pod_has_them(tmp_path: Path) -> None:
    assert read_settings(tmp_path) is None

    set_up_folder(tmp_path, "key")

    expected = ApproverSettings(*APPROVER, "TASK_REPOSITORY", "key")
    assert read_settings(tmp_path) == expected


def test_remembers_what_the_owner_saw_between_passes(tmp_path: Path) -> None:
    """Each pass is a new process."""
    looks = {
        "p": Look(("link", "url", "sha"), frozenset({"b", "a"}), "link"),
        "q": Look((None, None, None), frozenset()),
        "r": Look(None, frozenset({"c"}), "link", is_away=True),
    }
    store = FileLooks(tmp_path)
    assert store.load() == {}

    store.save(looks)

    assert FileLooks(tmp_path).load() == looks


@pytest.mark.parametrize(
    "content", ["", "[]", '{"p": 1}', '{"p": {"version": "abcd"}}']
)
def test_a_damaged_record_only_means_another_look(tmp_path: Path, content: str) -> None:
    (tmp_path / "approvals.json").write_text(content)

    assert FileLooks(tmp_path).load() == {}


def test_a_record_that_cannot_be_updated_is_forgotten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a full disk, an old one could approve code that changed and changed back."""
    store = FileLooks(tmp_path)
    store.save({"p": Look(("link", "url", "sha"), frozenset())})

    def full(*_: object) -> None:
        raise StateError("No space left")

    monkeypatch.setattr(files, "write_whole", full)
    with pytest.raises(StateError):
        store.save({"p": Look(None, frozenset())})

    assert store.load() == {}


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
    slug: str = APPROVER_SLUG,
    app_id: str = "12",
) -> str:
    (folder / ".env.k3s").write_text(f"{ENV}APPROVER_APP_ID=old\n")
    (folder / "downloaded.pem").write_text(key)

    def github(request: httpx.Request) -> httpx.Response:
        token = request.headers["Authorization"].removeprefix("Bearer ")
        if jwt.decode(token, options={"verify_signature": False})["iss"] != "12":
            return httpx.Response(401)
        # GitHub hides a private App from everyone but itself
        if request.url.path == "/app":
            return httpx.Response(200, json={"id": 12, "slug": slug})
        assert request.url.path == "/app/installations"
        found = [INSTALLED] if installed is None else installed
        return httpx.Response(200, json=found)

    def notion(request: httpx.Request) -> httpx.Response:
        users = [{"id": "bot", "type": "bot"}, *([ANA] if people is None else people)]
        return httpx.Response(200, json={"results": users, "has_more": False})

    chosen = Choices(folder / "downloaded.pem", app_id, owner)
    return set_up(folder, chosen, client(github), lambda _: client(notion))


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


@pytest.mark.parametrize(
    ("wrong", "message"),
    [
        ({"app_id": ""}, "APP_ID"),
        ({"app_id": "13"}, "doesn't accept this key for App 13"),
        ({"slug": "noel-hexrepo-harness"}, "is noel-hexrepo-harness, not"),
    ],
)
def test_setup_refuses_another_app(
    tmp_path: Path, key: str, wrong: dict[str, str], message: str
) -> None:
    """The agents' own App could never approve their work."""
    with pytest.raises(SetupError, match=message):
        run_setup(tmp_path, key, **wrong)  # type: ignore[arg-type]

    assert not (tmp_path / APPROVER_KEY_FILE).exists()


def test_setup_reports_a_file_that_is_not_a_key(tmp_path: Path) -> None:
    with pytest.raises(SetupError, match="usable key"):
        run_setup(tmp_path, "nonsense")


def test_setup_says_what_to_allow_when_notion_hides_people() -> None:
    refused = client(lambda _: httpx.Response(403))

    with pytest.raises(SetupError, match="read user information"):
        find_owner(refused, "")
