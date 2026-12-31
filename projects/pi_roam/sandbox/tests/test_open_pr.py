"""The real `open-pr` and the real service, with stand-ins for GitHub only."""

import base64
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

import httpx
import pytest
from git_commands import commit, git

from sandbox_github.adaptor import git_repository
from sandbox_github.interactor import server, tokens
from sandbox_github.interactor.server import Server, Service

SANDBOX = Path(__file__).parents[1]
OPEN_PR = SANDBOX / "bin/open-pr"
FULL_NAME = "someone/hexrepo"
BRANCH = "friends/login-fix"
PULL_URL = f"https://github.com/{FULL_NAME}/pull/7"
FAILED = "Publishing failed. Try again, and tell the owner if it keeps happening."
MEGABYTE = 1024 * 1024
MEDIA = {"do": "media", "branch": BRANCH, "name": "a.png", "size": 7}
PUBLISH = {
    "do": "publish",
    "branch": BRANCH,
    "title": "Fix the login",
    "body": "",
    "requested_by": "Sam",
    "is_ready": False,
    "size": 0,
}


@dataclass
class Api:
    """GitHub's API, with at most one pull request."""

    pull: dict[str, object] | None = None
    files: dict[str, str] = field(default_factory=dict)
    failures: dict[str, httpx.Response | Exception] = field(default_factory=dict)
    issued: list[str] = field(default_factory=list)
    used: list[str] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix(f"/repos/{FULL_NAME}")
        what = f"{request.method} {path.split('/')[1]}"
        failure = self.failures.get(what)
        if isinstance(failure, Exception):
            raise failure
        if failure:
            return failure
        sent = json.loads(request.content) if request.content else {}
        if what == "POST app":
            self.issued.append(f"made-up-{len(self.issued)}")
            token = {"token": self.issued[-1], "expires_at": "2026-12-31T13:00:00Z"}
            return httpx.Response(201, json=token)
        self.used.append(request.headers["authorization"].removeprefix("Bearer "))
        return self._answer(what, path, sent)

    def _answer(self, what: str, path: str, sent: dict[str, str]) -> httpx.Response:
        match what:
            case "GET pulls":
                return httpx.Response(200, json=[self.pull] if self.pull else [])
            case "POST pulls":
                self.pull = {
                    **sent,
                    "number": 7,
                    "node_id": "PR_made_up",
                    "html_url": PULL_URL,
                    "head": {"ref": sent["head"], "repo": {"full_name": FULL_NAME}},
                    "base": {"ref": sent["base"]},
                }
                return httpx.Response(201, json=self.pull)
            case "PATCH pulls":
                self.pull = (self.pull or {}) | sent
                return httpx.Response(200, json=self.pull)
            case "POST graphql":
                self.pull = (self.pull or {}) | {"draft": False}
                marked = {"markPullRequestReadyForReview": {"clientMutationId": None}}
                return httpx.Response(200, json={"data": marked})
            case "GET contents":
                return httpx.Response(404)
            case "PUT contents":
                self.files[path] = sent["content"]
                return httpx.Response(201, json={"commit": {"sha": "c" * 40}})
        raise AssertionError(f"unexpected: {what}")


@dataclass(frozen=True)
class World:
    api: Api
    github: Path
    clone: Path
    socket: Path
    data: Path
    folder: Path

    def open_pr(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [OPEN_PR, *arguments],
            check=False,
            cwd=self.clone,
            env=os.environ | {"OPEN_PR_SOCKET": str(self.socket)},
            capture_output=True,
            text=True,
            timeout=30,
        )

    def publish(self, *more: str) -> subprocess.CompletedProcess[str]:
        body = self.folder / "body.md"
        body.write_text("It works.\n")
        text = ("--title", "Fix the login", "--body-file", str(body))
        return self.open_pr(*text, "--for", "Sam", *more)

    def work(self, branch: str = BRANCH) -> str:
        git(self.clone, "checkout", "-q", "-B", branch)
        return commit(self.clone, "change")

    def branches(self) -> dict[str, str]:
        listed = git(
            self.github, "for-each-ref", "--format=%(refname:short) %(objectname)"
        )
        return dict(line.split(" ") for line in listed.splitlines())

    def ask(self, message: object, content: bytes = b"") -> dict[str, str]:
        return ask(self.socket, message, content)


def connect(path: Path) -> socket.socket:
    connection = socket.socket(socket.AF_UNIX)
    connection.settimeout(15)
    connection.connect(str(path))
    return connection


def ask(path: Path, message: object, content: bytes = b"") -> dict[str, str]:
    """What the service answers to a message that `open-pr` might not send."""
    line = message if isinstance(message, bytes) else json.dumps(message).encode()
    with connect(path) as connection:
        try:
            connection.sendall(line + b"\n" + content)
        except (BrokenPipeError, ConnectionResetError):
            pass  # It may answer before it has read everything
        return read_answer(connection)


def read_answer(connection: socket.socket) -> dict[str, str]:
    with connection.makefile("rb") as answers:
        answer = json.loads(answers.readline())
    assert isinstance(answer, dict)
    return answer


@pytest.fixture
def short_folder() -> Iterator[Path]:
    """A socket's address must be short, and tmp_path often isn't."""
    with tempfile.TemporaryDirectory(prefix="open-pr-") as folder:
        yield Path(folder)


@pytest.fixture
def world(
    tmp_path: Path, short_folder: Path, monkeypatch: pytest.MonkeyPatch, app_key: str
) -> Iterator[World]:
    github, clone = tmp_path / "github.git", tmp_path / "clone"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(github))
    git(tmp_path, "clone", "-q", str(github), str(clone))
    git(clone, "checkout", "-q", "-B", "main")
    commit(clone, "readme")
    git(clone, "push", "-q", "origin", "main")
    key_path = tmp_path / "key.pem"
    key_path.write_text(app_key)
    monkeypatch.setattr(tokens, "KEY_PATH", key_path)
    monkeypatch.setenv("GITHUB_APP_ID", "1")
    monkeypatch.setenv("GITHUB_APP_INSTALLATION_ID", "2")
    monkeypatch.setenv("GITHUB_REPOSITORY", FULL_NAME)
    api, data, path = Api(), tmp_path / "data", short_folder / "socket"
    path.touch()  # An old one, which mustn't stop the service from starting
    client = httpx.Client(transport=httpx.MockTransport(api))
    service = Service(FULL_NAME, data, client, str(github))
    with client, Server(path, service) as running:
        thread = threading.Thread(target=running.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield World(api, github, clone, path, data, tmp_path)
        finally:
            running.shutdown()
            thread.join()


def test_publishes_a_branch_and_prints_the_pull_request(world: World) -> None:
    main = world.branches()["main"]
    sha = world.work()

    done = world.publish()

    assert (done.returncode, done.stdout, done.stderr) == (0, f"{PULL_URL}\n", "")
    assert world.branches() == {"main": main, BRANCH: sha}
    assert world.api.pull is not None
    assert world.api.pull["title"] == "Fix the login"
    assert world.api.pull["body"] == "It works.\n\nRequested by Sam"
    assert world.api.pull["draft"] is True


def test_changes_only_the_text_without_new_commits(world: World) -> None:
    sha = world.work()
    world.publish()
    git(world.clone, "fetch", "-q", "origin", f"{BRANCH}:refs/remotes/origin/main")

    done = world.publish("--title", "Better title", "--ready")

    assert (done.returncode, done.stdout) == (0, f"{PULL_URL}\n")
    assert world.branches()[BRANCH] == sha
    assert world.api.pull is not None
    assert world.api.pull["title"] == "Better title"
    assert world.api.pull["draft"] is False


def test_publishes_only_what_is_committed(world: World) -> None:
    world.work()
    (world.clone / "forgotten").write_text("new")
    (world.clone / "readme").write_text("changed")

    done = world.publish()

    assert (done.returncode, done.stdout) == (0, f"{PULL_URL}\n")
    assert "aren't committed" in done.stderr
    assert "forgotten" in done.stderr and "readme" in done.stderr
    assert git(world.github, "show", f"{BRANCH}:readme") == "readme"
    names = git(world.github, "ls-tree", "--name-only", BRANCH)
    assert names.split() == ["change", "readme"]


def test_starts_from_a_fresh_copy_when_it_has_grown_too_large(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused bundles leave their objects, which would fill the disk."""
    world.work()
    world.publish()
    left = world.data / "repository/objects/left"
    left.write_bytes(os.urandom(2 * MEGABYTE))
    commit(world.clone, "second")
    assert world.publish().returncode == 0
    assert left.exists()

    monkeypatch.setattr(git_repository, "MAX_DISK", MEGABYTE)
    sha = commit(world.clone, "third")

    assert world.publish().returncode == 0
    assert world.branches()[BRANCH] == sha
    assert not left.exists()


def test_sends_images_and_prints_markdown_for_each(world: World) -> None:
    world.work()
    for name in ("b.png", "a.gif"):
        (world.folder / name).write_bytes(b"picture")

    done = world.open_pr(
        "media", str(world.folder / "b.png"), str(world.folder / "a.gif")
    )

    address = f"https://github.com/{FULL_NAME}/blob/{'c' * 40}/{BRANCH}"
    assert done.stdout.splitlines() == [
        f"![b]({address}/b.png?raw=true)",
        f"![a]({address}/a.gif?raw=true)",
    ]
    assert (done.returncode, done.stderr) == (0, "")
    assert list(world.api.files) == [
        f"/contents/{BRANCH}/b.png",
        f"/contents/{BRANCH}/a.gif",
    ]


def test_sends_the_largest_image_whole_and_no_larger_one(world: World) -> None:
    world.work()
    image = world.folder / "a.png"
    image.write_bytes(os.urandom(10 * MEGABYTE))

    assert world.open_pr("media", str(image)).returncode == 0
    sent = base64.b64decode(world.api.files[f"/contents/{BRANCH}/a.png"])
    assert sent == image.read_bytes()

    with image.open("ab") as file:
        file.write(b"more")
    done = world.open_pr("media", str(image))
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == "That is too big: at most 10 MB can be sent.\n"


def detach(world: World) -> None:
    git(world.clone, "checkout", "-q", "--detach")


def lose_main(world: World) -> None:
    world.work()
    git(world.clone, "update-ref", "-d", "refs/remotes/origin/main")


def leave(world: World) -> None:
    shutil.rmtree(world.clone / ".git")


@pytest.mark.parametrize(
    ("prepare", "advice"),
    [
        (lambda world: None, "git switch -c friends/"),
        (detach, "git switch -c friends/"),
        (leave, "Run this inside your clone"),
        (lose_main, "git fetch origin +refs/heads/main:refs/remotes/origin/main"),
        # These come from the service
        (lambda world: world.work("feat/x"), "Only these branches"),
        (
            lambda world: git(world.clone, "checkout", "-qb", BRANCH),
            "Commit your work first",
        ),
    ],
    ids=["main", "detached", "no clone", "no origin/main", "other branch", "no work"],
)
def test_shows_a_refusal_in_plain_words(
    world: World, prepare: Callable[[World], object], advice: str
) -> None:
    before = world.branches()
    prepare(world)

    done = world.publish()

    assert (done.returncode, done.stdout) == (1, "")
    assert advice in done.stderr
    assert "Traceback" not in done.stderr
    assert world.branches() == before


def test_explains_a_file_it_cannot_read(world: World) -> None:
    world.work()
    missing = str(world.folder / "missing")

    for arguments in (("--title", "T", "--body-file", missing), ("media", missing)):
        done = world.open_pr(*arguments)

        assert done.returncode == 1
        assert done.stderr == f"Couldn't read {missing}: No such file or directory\n"


def test_says_the_commits_arrived_when_the_pull_request_fails(world: World) -> None:
    sha = world.work()
    world.api.failures["POST pulls"] = httpx.Response(500)

    done = world.publish()

    assert done.returncode == 1
    assert done.stderr.startswith("Your commits are published, but")
    assert world.branches()[BRANCH] == sha


@pytest.mark.parametrize(
    "failure", [httpx.Response(500), RuntimeError("made-up-secret")]
)
def test_without_a_token_nothing_is_published(
    world: World,
    failure: httpx.Response | Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    world.work()
    before = world.branches()
    world.api.failures["POST app"] = failure

    done = world.publish()

    assert (done.returncode, done.stdout, done.stderr) == (1, "", f"{FAILED}\n")
    assert world.branches() == before
    expected = "RuntimeError" if isinstance(failure, Exception) else "answered 500"
    assert expected in caplog.text and "made-up-secret" not in caplog.text


def test_each_request_uses_one_token_of_its_own_and_leaves_no_trace(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    world.work()

    first = world.publish()
    assert set(world.api.used) == {"made-up-0"}
    world.api.used.clear()
    world.api.failures["PATCH pulls"] = httpx.Response(500)
    second = world.publish()

    assert set(world.api.used) == {"made-up-1"}
    assert world.api.issued == ["made-up-0", "made-up-1"]
    said = first.stdout + first.stderr + second.stdout + second.stderr + caplog.text
    assert "made-up" not in said
    # The bundle is gone too, after a failure as well
    assert [path.name for path in world.data.iterdir()] == ["repository"]
    files = [path for path in world.data.rglob("*") if path.is_file()]
    assert not [path for path in files if b"made-up" in path.read_bytes()]


@pytest.mark.parametrize(
    ("message", "answer"),
    [
        (PUBLISH | {"size": 100 * MEGABYTE + 1}, "at most 100 MB"),
        (MEDIA | {"size": 10 * MEGABYTE + 1}, "at most 10 MB"),
        (MEDIA | {"size": 0}, "empty"),
        (MEDIA | {"size": -1}, "size"),
        (MEDIA | {"branch": "main"}, "Only these branches"),
        (MEDIA | {"name": "../a.png"}, "Only pictures"),
        (PUBLISH | {"title": "", "size": 5}, "title"),
    ],
)
def test_refuses_too_much_before_reading_it(
    world: World, message: dict[str, object], answer: str
) -> None:
    started = time.monotonic()

    assert answer in world.ask(message)["error"]

    assert time.monotonic() - started < 2  # Well before it gives up on the bytes
    assert world.api.issued == []


def test_refuses_a_first_line_that_never_ends(world: World) -> None:
    assert "too long" in world.ask(b"x" * (3 * MEGABYTE))["error"]


def test_a_client_that_stops_halfway_does_not_block_the_next(world: World) -> None:
    with connect(world.socket) as stopped:
        stopped.sendall(json.dumps(MEDIA).encode() + b"\nhalf")
        started = time.monotonic()

        assert "ok" in world.ask(MEDIA, b"picture")

        assert time.monotonic() - started < 5
        assert "didn't arrive completely" in read_answer(stopped)["error"]


@pytest.mark.parametrize("start", [b"", json.dumps(MEDIA | {"size": 100}).encode()])
def test_a_client_that_sends_slowly_is_cut_off(
    world: World, monkeypatch: pytest.MonkeyPatch, start: bytes
) -> None:
    monkeypatch.setattr(server, "REQUEST_SECONDS", 1)

    with connect(world.socket) as slow:
        slow.sendall(start + b"\n" if start else b"")
        started = time.monotonic()
        with pytest.raises((BrokenPipeError, ConnectionResetError)):
            while time.monotonic() - started < 5:
                slow.sendall(b"x")
                time.sleep(0.1)

        assert "didn't arrive completely" in read_answer(slow)["error"]
    assert world.api.files == {}


def test_nonsense_does_not_stop_the_service(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    without_title = {name: PUBLISH[name] for name in PUBLISH if name != "title"}
    nonsense: list[object] = [
        b"",
        b"not json",
        b"\xff\xfe",
        b"[" * 100_000,
        [],
        None,
        {},
        PUBLISH | {"do": "merge"},
        PUBLISH | {"do": ["publish"]},
        PUBLISH | {"body": None},
        PUBLISH | {"is_ready": "yes"},
        PUBLISH | {"size": True},
        PUBLISH | {"size": "5"},
        PUBLISH | {"size": 1.5},
        PUBLISH | {"title": "\ud800"},
        without_title,
    ]

    for message in nonsense:
        error = world.ask(message)["error"]
        assert error and error != FAILED, message
    for leaves in (b"", b"{", json.dumps(MEDIA).encode() + b"\npicture"):
        with connect(world.socket) as connection:
            connection.sendall(leaves)

    assert "ok" in world.ask(MEDIA, b"picture")
    assert "Traceback" not in caplog.text


def test_says_when_the_service_is_not_there(world: World) -> None:
    world.work()
    dead = world.socket.parent / "dead"
    with socket.socket(socket.AF_UNIX) as left_behind:
        left_behind.bind(str(dead))

    for path in (dead, world.socket.parent / "missing"):
        done = replace(world, socket=path).publish()

        assert (done.returncode, done.stdout) == (1, "")
        assert done.stderr == "Publishing isn't available here. Tell the owner.\n"


def test_does_not_say_nothing_happened_when_the_service_stops(
    world: World, short_folder: Path
) -> None:
    world.work()
    with socket.socket(socket.AF_UNIX) as listening:
        listening.bind(str(short_folder / "stops"))
        listening.listen()

        def stop() -> None:
            connection, _ = listening.accept()
            with connection:
                connection.recv(100)

        thread = threading.Thread(target=stop)
        thread.start()
        done = replace(world, socket=short_folder / "stops").publish()
        thread.join()

    assert done.returncode == 1
    assert "may have been published" in done.stderr
    assert "Traceback" not in done.stderr


def test_the_socket_is_for_its_user_and_group(world: World) -> None:
    assert world.socket.stat().st_mode & 0o777 == 0o660


def test_starts_from_its_settings_and_stops_when_told(
    tmp_path: Path, short_folder: Path
) -> None:
    """The process that stage 2 starts. Without a key, it never asks GitHub."""
    path, data = short_folder / "socket", tmp_path / "data"
    data.mkdir()
    # By a service that was killed
    (data / "bundle-left").touch()
    (data / "repository/incoming-left").mkdir(parents=True)
    source = f"{SANDBOX / 'src'}{os.pathsep}{SANDBOX.parents[1] / 'openhands/src'}"
    settings = {
        "PATH": os.environ["PATH"],
        "PYTHONPATH": source,
        "HTTPS_PROXY": "http://127.0.0.1:9",  # In case this computer has a key
        "GITHUB_APP_ID": "1",
        "GITHUB_APP_INSTALLATION_ID": "2",
        "GITHUB_REPOSITORY": FULL_NAME,
        "OPEN_PR_SOCKET": str(path),
        "OPEN_PR_DATA": str(data),
    }
    command = [sys.executable, "-m", "sandbox_github.interactor.server"]
    with subprocess.Popen(
        command, env=settings, stderr=subprocess.PIPE, text=True
    ) as process:
        try:
            deadline = time.monotonic() + 15
            while not path.exists():
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)
            answer = ask(path, MEDIA, b"picture")
            process.send_signal(signal.SIGTERM)
            _, logged = process.communicate(timeout=10)
        finally:
            process.kill()

    assert answer == {"error": FAILED}
    assert process.returncode == 0
    assert "Kept the previous token." in logged and "Traceback" not in logged
    assert list(data.iterdir()) == []


def test_does_not_start_without_a_repository(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)

    assert server.main() == 1
    assert "GITHUB_REPOSITORY is not set" in caplog.text


@pytest.mark.parametrize("value", ["", "data"])
def test_does_not_start_without_a_full_path_for_its_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    value: str,
) -> None:
    """Or it would delete a folder called `repository` wherever it was started."""
    kept = tmp_path / value / "repository"
    kept.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", FULL_NAME)
    monkeypatch.setenv("OPEN_PR_DATA", value)
    monkeypatch.setenv("OPEN_PR_SOCKET", str(tmp_path / "missing/socket"))

    assert server.main() == 1

    assert kept.exists()
    assert "OPEN_PR_DATA must be a full path, such as /data" in caplog.text
