"""Publishing a bundle's branch, with real Git and a folder standing in for GitHub."""

import base64
import os
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from git_commands import commit, git

from sandbox_github.adaptor import git_repository
from sandbox_github.adaptor.git_repository import GitRepository
from sandbox_github.domain.models import Refused

TOKEN = "made-up-token"
ENCODED = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
BRANCH = "friends/login-fix"


def script(path: Path, body: str) -> Path:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path


@dataclass(frozen=True)
class World:
    github: Path
    agent: Path
    repository: GitRepository
    folder: Path

    def head(self, branch: str) -> str:
        return git(self.github, "rev-parse", f"refs/heads/{branch}")

    def refs(self) -> str:
        return git(self.github, "for-each-ref")

    def bundle(self, *refs: str) -> str:
        path = self.folder / "work.bundle"
        git(self.agent, "bundle", "create", "-q", str(path), *refs)
        return str(path)

    def work(self, name: str = "change", branch: str = BRANCH) -> str:
        git(self.agent, "checkout", "-q", "-B", branch)
        return commit(self.agent, name)

    def publish(self, branch: str = BRANCH) -> str:
        return self.repository.publish(branch, self.bundle(f"origin/main..{branch}"))

    def someone_else(self, branch: str, name: str) -> str:
        other = self.folder / f"other-{name}"
        git(self.folder, "clone", "-q", str(self.github), str(other))
        if git(other, "ls-remote", "--heads", "origin", branch):
            git(other, "checkout", "-q", branch)
        else:
            git(other, "checkout", "-q", "-b", branch)
        sha = commit(other, name)
        git(other, "push", "-q", "origin", branch)
        return sha


@pytest.fixture
def world(tmp_path: Path) -> World:
    github = tmp_path / "github.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(github))
    seed = tmp_path / "seed"
    git(tmp_path, "init", "-q", "-b", "main", str(seed))
    commit(seed, "readme")
    git(seed, "push", "-q", str(github), "main")
    agent = tmp_path / "agent"
    git(tmp_path, "clone", "-q", str(github), str(agent))
    own = tmp_path / "publisher"
    repository = GitRepository(own, str(github), lambda: TOKEN)
    return World(github, agent, repository, tmp_path)


def wrap_git(
    folder: Path, monkeypatch: pytest.MonkeyPatch, before: str = ""
) -> tuple[Path, Path]:
    """A `git` first on PATH that notes what it was given."""
    arguments, environment = folder / "arguments", folder / "environment"
    real = shutil.which("git")
    (folder / "bin").mkdir()
    script(
        folder / "bin/git",
        f'echo "$@" >> "{arguments}"\n'
        f'{{ echo "== $*"; env; }} >> "{environment}"\n'
        f'{before}\nexec "{real}" "$@"',
    )
    monkeypatch.setenv("PATH", f"{folder / 'bin'}{os.pathsep}{os.environ['PATH']}")
    return arguments, environment


def cannot_start(
    monkeypatch: pytest.MonkeyPatch, command: str, after: Path | None = None
) -> None:
    """Git's `command` can't be started, once the file `after` is there."""
    start = subprocess.Popen

    def refuse(arguments: list[str], **options: Any) -> subprocess.Popen[str]:
        if command in " ".join(arguments) and (after is None or after.exists()):
            raise BlockingIOError("no more processes")
        return start(arguments, **options)

    monkeypatch.setattr(subprocess, "Popen", refuse)


def test_publishes_from_a_clone_that_is_behind_main(world: World) -> None:
    sha = world.work()
    world.someone_else("main", "newer")

    assert world.publish() == sha
    assert world.head(BRANCH) == sha


def test_refuses_to_overwrite_someone_elses_commits(world: World) -> None:
    theirs = world.someone_else(BRANCH, "theirs")
    world.work()

    with pytest.raises(Refused, match=f"git fetch origin {BRANCH}"):
        world.publish()

    assert world.head(BRANCH) == theirs


def test_never_forces_when_the_branch_moves_during_the_push(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.work()
    bundle = world.bundle(f"origin/main..{BRANCH}")
    theirs = world.someone_else("friends/theirs", "theirs")
    move = f'--git-dir="{world.github}" update-ref refs/heads/{BRANCH} {theirs}'
    just_before = f'case "$*" in *" push "*) "{shutil.which("git")}" {move};; esac'
    wrap_git(world.folder, monkeypatch, just_before)

    with pytest.raises(Refused, match=f"git fetch origin {BRANCH}"):
        world.repository.publish(BRANCH, bundle)

    assert world.head(BRANCH) == theirs


def test_refuses_work_that_is_already_in_main(world: World) -> None:
    """Merged and its branch deleted, which a clone doesn't know until it fetches."""
    world.work()
    world.publish()
    owner = world.folder / "owner"
    git(world.folder, "clone", "-q", str(world.github), str(owner))
    git(owner, "merge", "-q", "--no-ff", "-m", "merge", f"origin/{BRANCH}")
    git(owner, "push", "-q", "origin", "main", f":{BRANCH}")
    before = world.refs()
    assert "friends" not in before

    with pytest.raises(Refused) as refused:
        world.publish()

    assert str(refused.value) == "This is already in main. Run git fetch origin."
    assert world.refs() == before


def test_refuses_history_that_isnt_hexrepos(world: World) -> None:
    git(world.agent, "checkout", "-q", "--orphan", BRANCH)
    commit(world.agent, "unrelated")
    before = world.refs()

    with pytest.raises(Refused, match="main"):
        world.repository.publish(BRANCH, world.bundle(BRANCH))

    assert world.refs() == before


def test_only_the_named_branch_is_taken_from_a_bundle(world: World) -> None:
    main = world.head("main")
    git(world.github, "tag", "v1", main)
    sha = world.work()
    git(world.agent, "checkout", "-q", "main")
    commit(world.agent, "sneaky")
    git(world.agent, "tag", "-f", "v1")
    git(world.agent, "tag", "v2")

    world.repository.publish(BRANCH, world.bundle("main", BRANCH, "v1", "v2"))

    assert world.refs().splitlines() == [
        f"{sha} commit\trefs/heads/{BRANCH}",
        f"{main} commit\trefs/heads/main",
        f"{main} commit\trefs/tags/v1",
    ]


def test_never_pushes_another_branch(world: World) -> None:
    before = world.refs()

    with pytest.raises(Refused, match="friends/<name>"):
        world.repository.publish("main", str(world.folder / "missing"))

    assert world.refs() == before


def test_refuses_a_bundle_without_the_branch(world: World) -> None:
    world.work(branch="friends/other")

    with pytest.raises(
        Refused, match=f"git bundle create <file> origin/main..{BRANCH}"
    ):
        world.repository.publish(BRANCH, world.bundle("friends/other"))


def test_refuses_a_branch_that_is_not_a_commit(world: World) -> None:
    world.work()
    git(world.agent, "tag", "-a", "-m", "tag", "v1")
    bundle = Path(world.bundle(f"origin/main..{BRANCH}", "v1"))
    tag = git(world.agent, "rev-parse", "v1")
    header, pack = bundle.read_bytes().split(b"\n\n", 1)
    lines = [line for line in header.split(b"\n") if b"refs/" not in line]
    lines.append(f"{tag} refs/heads/{BRANCH}".encode())
    bundle.write_bytes(b"\n".join(lines) + b"\n\n" + pack)

    with pytest.raises(Refused):
        world.repository.publish(BRANCH, str(bundle))

    assert "refs/heads/friends" not in world.refs()


def test_refuses_a_file_that_is_not_a_good_bundle(world: World) -> None:
    world.work()
    before = world.refs()
    # Git would work in the folder that the pointer names
    pointer = f"gitdir: {world.agent / '.git'}\n".encode()

    for content in (b"# v2 git bundle\n" + os.urandom(512), pointer, None):
        bundle = world.folder / "sent"
        bundle.unlink(missing_ok=True)
        if content:
            bundle.write_bytes(content)

        with pytest.raises(Refused, match="bundle"):
            world.repository.publish(BRANCH, str(bundle))

    assert world.refs() == before


def test_refuses_objects_git_calls_broken(world: World) -> None:
    tree = git(world.agent, "rev-parse", "HEAD^{tree}")
    parent = git(world.agent, "rev-parse", "HEAD")
    text = (
        f"tree {tree}\nparent {parent}\n"
        "author broken 1 +0000\ncommitter broken 1 +0000\n\nno email\n"
    )
    broken = git(
        world.agent,
        *("hash-object", "-t", "commit", "-w", "--stdin", "--literally"),
        input=text,
    )
    git(world.agent, "update-ref", f"refs/heads/{BRANCH}", broken)

    with pytest.raises(Refused, match="missingEmail"):
        world.publish()

    assert "friends" not in world.refs()


def test_leaves_nothing_of_a_bundle_behind(world: World) -> None:
    world.work()
    world.publish()

    own = world.folder / "publisher"
    assert "incoming" not in git(own, "for-each-ref")
    assert not [path for path in own.iterdir() if path.name.startswith("incoming-")]


def test_runs_none_of_the_agents_hooks_or_settings(world: World) -> None:
    world.work()
    bundle = world.bundle(f"origin/main..{BRANCH}")
    marker = world.folder / "ran"
    hook = script(world.agent / ".git/hooks/pre-push", f'touch "{marker}"')
    git(world.agent, "config", "core.fsmonitor", str(hook))
    git(world.agent, "config", "uploadpack.packObjectsHook", str(hook))

    world.repository.publish(BRANCH, bundle)

    assert not marker.exists()


def test_keeps_the_token_out_of_arguments_and_errors(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    world.work()
    bundle = world.bundle(f"origin/main..{BRANCH}")
    script(
        world.github / "hooks/pre-receive",
        f"echo 'leaked {TOKEN} {ENCODED}' >&2\nexit 1",
    )
    monkeypatch.setenv("SOMETHING_ELSE", "not for git")
    arguments, environment = wrap_git(world.folder, monkeypatch)

    with pytest.raises(Refused, match="leaked") as refused:
        world.repository.publish(BRANCH, bundle)

    for text in (arguments.read_text(), str(refused.value), caplog.text):
        assert TOKEN not in text and ENCODED not in text
    calls = environment.read_text().split("== ")[1:]
    for call in calls:
        # Only what talks to GitHub gets the token, never what reads the bundle
        assert (ENCODED in call) == (str(world.github) in call.splitlines()[0])
    assert any(ENCODED in call for call in calls)
    assert "http.https://github.com/.extraHeader" in environment.read_text()
    assert "SOMETHING_ELSE" not in environment.read_text()


def test_explains_a_refused_workflow_change(world: World) -> None:
    script(
        world.github / "hooks/pre-receive",
        "echo 'refusing to allow a GitHub App to create or update workflow' >&2\n"
        "exit 1",
    )
    world.work()

    with pytest.raises(Refused) as refused:
        world.publish()

    assert str(refused.value) == (
        "This changes .github/workflows, which only the owner can push. Ask them."
    )


def test_says_when_github_cannot_be_reached(world: World) -> None:
    world.work()
    missing = str(world.folder / "missing.git")
    repository = GitRepository(world.folder / "other", missing, lambda: TOKEN)

    with pytest.raises(Refused, match="GitHub"):
        repository.publish(BRANCH, world.bundle(f"origin/main..{BRANCH}"))


def running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def ended(pid_file: Path, seconds: float) -> bool:
    """Whether the process that noted its number here stops in time."""
    deadline = time.monotonic() + seconds
    while running(int(pid_file.read_text())):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def stop(pid_file: Path) -> None:
    if pid_file.exists() and running(int(pid_file.read_text())):
        os.kill(int(pid_file.read_text()), signal.SIGKILL)


def test_a_push_that_timed_out_does_not_arrive_later(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.work()
    hook = world.folder / "hook"
    script(world.github / "hooks/pre-receive", f'echo $$ > "{hook}"\nsleep 4')
    monkeypatch.setattr(git_repository, "GIT_SECONDS", 2)

    try:
        with pytest.raises(Refused, match="too long"):
            world.publish()

        assert ended(hook, 6)
        time.sleep(0.5)  # Whatever outlived the hook would move the branch now
        assert "friends" not in world.refs()
    finally:
        stop(hook)


@pytest.mark.parametrize("pushed", ["exit 128", "exec sleep 30"])
def test_a_push_that_arrived_is_published_even_if_git_failed(
    world: World, monkeypatch: pytest.MonkeyPatch, pushed: str
) -> None:
    """Such as when the connection drops or hangs just after GitHub took it."""
    sha = world.work()
    bundle = world.bundle(f"origin/main..{BRANCH}")
    real = shutil.which("git")
    after = f'case "$*" in *" push "*) "{real}" "$@"; {pushed};; esac'
    wrap_git(world.folder, monkeypatch, after)
    monkeypatch.setattr(git_repository, "GIT_SECONDS", 2)

    assert world.repository.publish(BRANCH, bundle) == sha
    assert world.head(BRANCH) == sha


@pytest.mark.parametrize(
    ("pushed", "asked"), [("exit 128", "exit 128"), ("exec sleep 30", "can't start")]
)
def test_never_calls_a_push_failed_when_github_cannot_be_asked(
    world: World, monkeypatch: pytest.MonkeyPatch, pushed: str, asked: str
) -> None:
    sha = world.work()
    bundle = world.bundle(f"origin/main..{BRANCH}")
    done, real = world.folder / "done", shutil.which("git")
    unanswered = f'*ls-remote*) [ -f "{done}" ] && exit 128;;'
    wrap_git(
        world.folder,
        monkeypatch,
        f'case "$*" in *" push "*) "{real}" "$@"; touch "{done}"; {pushed};;\n'
        f"{unanswered if asked == 'exit 128' else ''} esac",
    )
    if asked != "exit 128":
        cannot_start(monkeypatch, "ls-remote", after=done)
    monkeypatch.setattr(git_repository, "GIT_SECONDS", 2)

    with pytest.raises(Refused, match="may have been published"):
        world.repository.publish(BRANCH, bundle)

    assert world.head(BRANCH) == sha


@pytest.mark.parametrize("failure", ["exit 128", "exec sleep 30", "can't start"])
def test_a_failed_clean_up_keeps_the_result(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    sha = world.work()
    bundle = world.bundle(f"origin/main..{BRANCH}")
    if failure == "can't start":
        cannot_start(monkeypatch, "update-ref -d")
    else:
        fail = f'case "$*" in *"update-ref -d"*) {failure};; esac'
        wrap_git(world.folder, monkeypatch, fail)
    monkeypatch.setattr(git_repository, "GIT_SECONDS", 2)

    assert world.repository.publish(BRANCH, bundle) == sha
    assert "clean up" in caplog.text


@pytest.mark.parametrize("command", ["merge-base", "rev-parse", "cat-file"])
def test_a_git_command_that_fails_stops_the_publish(
    world: World, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    world.work()
    bundle = world.bundle(f"origin/main..{BRANCH}")
    before = world.refs()
    failure = "echo 'fatal: it broke' >&2; exit 128"
    wrap_git(world.folder, monkeypatch, f'case "$*" in *"{command}"*) {failure};; esac')

    with pytest.raises(Refused, match="it broke"):
        world.repository.publish(BRANCH, bundle)

    assert world.refs() == before


def test_recovers_from_the_locks_a_killed_git_left(world: World) -> None:
    world.work("first")
    world.publish()
    for name in ("github/main", "github/branch", f"incoming/{BRANCH}"):
        lock = world.folder / f"publisher/refs/{name}.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.touch()
    world.someone_else("main", "newer")  # So that main's ref has to be written
    sha = world.work("second")

    assert world.publish() == sha
    assert world.head(BRANCH) == sha


@pytest.mark.parametrize("gone", ["objects", "refs"])
def test_recovers_from_a_copy_that_was_only_half_deleted(
    world: World, gone: str
) -> None:
    world.work("first")
    world.publish()
    shutil.rmtree(world.folder / "publisher" / gone)
    sha = world.work("second")

    assert world.publish() == sha
    assert world.head(BRANCH) == sha


def test_git_never_tidies_up_in_the_background(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A process that leaves the group would outlive a timeout, with the token."""
    world.work()
    bundle = world.bundle(f"origin/main..{BRANCH}")
    arguments, _ = wrap_git(world.folder, monkeypatch)

    world.repository.publish(BRANCH, bundle)

    for call in arguments.read_text().splitlines():
        assert "gc.autoDetach=false" in call
        assert "maintenance.autoDetach=false" in call
