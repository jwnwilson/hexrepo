"""Publishing a bundle's branch, with real Git and a folder standing in for GitHub."""

import base64
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from sandbox_github.adaptor import git_repository
from sandbox_github.adaptor.git_repository import GitRepository
from sandbox_github.domain.models import Refused

TOKEN = "made-up-token"
ENCODED = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
BRANCH = "friends/login-fix"


@pytest.fixture(autouse=True)
def own_git_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never this computer's settings, and an identity to commit with."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@invalid")


def git(folder: Path, *arguments: str, input: str | None = None) -> str:
    done = subprocess.run(
        ["git", *arguments],
        cwd=folder,
        input=input,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def commit(folder: Path, name: str) -> str:
    (folder / name).write_text(name)
    git(folder, "add", name)
    git(folder, "commit", "-qm", name)
    return git(folder, "rev-parse", "HEAD")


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


def test_publishes_a_new_branch(world: World) -> None:
    main = world.head("main")
    sha = world.work()

    assert world.publish() == sha
    assert world.head(BRANCH) == sha
    assert world.head("main") == main


def test_publishes_from_a_clone_that_is_behind_main(world: World) -> None:
    sha = world.work()
    world.someone_else("main", "newer")

    assert world.publish() == sha
    assert world.head(BRANCH) == sha


def test_adds_commits_to_a_branch_that_exists(world: World) -> None:
    world.work("first")
    world.publish()
    sha = world.work("second", "friends/next")
    git(world.agent, "branch", "-f", BRANCH, "friends/next")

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


@pytest.mark.parametrize("branch", ["main", "refs/tags/v1", "feat/x"])
def test_never_pushes_another_branch(world: World, branch: str) -> None:
    before = world.refs()

    with pytest.raises(Refused, match="friends/<name>"):
        world.repository.publish(branch, str(world.folder / "missing"))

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


def test_refuses_a_broken_bundle(world: World) -> None:
    bundle = world.folder / "broken.bundle"
    for content in (os.urandom(512), b"# v2 git bundle\n" + os.urandom(512)):
        bundle.write_bytes(content)

        with pytest.raises(Refused, match="bundle"):
            world.repository.publish(BRANCH, str(bundle))


def test_refuses_a_file_that_points_at_a_repository(world: World) -> None:
    """Git would run inside the folder it points at, which the agent can write to."""
    world.work()
    pointer = world.folder / "pointer"
    pointer.write_text(f"gitdir: {world.agent / '.git'}\n")

    with pytest.raises(Refused, match="bundle"):
        world.repository.publish(BRANCH, str(pointer))

    assert "friends" not in world.refs()


@pytest.mark.parametrize("kind", ["link", "folder", "pipe", "nothing"])
def test_only_reads_a_plain_file(world: World, kind: str) -> None:
    world.work()
    real = world.bundle(f"origin/main..{BRANCH}")
    path = world.folder / kind
    if kind == "link":
        path.symlink_to(real)
    elif kind == "folder":
        path = world.agent
    elif kind == "pipe":
        os.mkfifo(path)

    with pytest.raises(Refused, match="bundle"):
        world.repository.publish(BRANCH, str(path))

    assert "friends" not in world.refs()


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


def test_gives_up_on_git_that_hangs(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.work()
    bundle = world.bundle(f"origin/main..{BRANCH}")
    wrap_git(world.folder, monkeypatch, "exec sleep 5")
    monkeypatch.setattr(git_repository, "GIT_SECONDS", 0.2)

    with pytest.raises(Refused, match="too long"):
        world.repository.publish(BRANCH, bundle)
