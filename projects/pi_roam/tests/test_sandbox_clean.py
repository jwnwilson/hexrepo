"""Runs the real functions that clean a sandbox, on made-up home folders.

It stops only the programs it is given, and a test gives it only those that the
test started. The command itself refuses to run outside a sandbox.
scripts/check-image.sh runs it for real, in a container.
"""

import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

FILES = Path(__file__).resolve().parents[1] / "image/sandbox"
TODAY = date(2027, 3, 20)
WAIT_SECONDS = 10
ANSWER_SECONDS = 0.5
# Keeps its containers and volumes in files. `run` does what a container would,
# because the folder has the same path there.
DOCKER = """#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo "$*" >> calls
[[ ! -e broken ]] || { echo "Cannot connect to the Docker daemon" >&2; exit 1; }
case "$1 $2" in
  "ps "*) cat containers ;;
  "volume ls") cat volumes ;;
  "rm "*) : > containers ;;
  "volume rm") : > volumes ;;
  "network prune") ;;
  "run "*)
    [[ ! -e offline ]] || { echo "Unable to pull" >&2; exit 125; }
    while [[ "$1" != alpine:*@sha256:* ]]; do shift; done
    "${@:2}" ;;
  *) exit 64 ;;
esac
"""


def load() -> ModuleType:
    """The command has no .py ending, so that people can type its name."""
    loader = SourceFileLoader("sandbox_clean", str(FILES / "clean"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def script() -> ModuleType:
    return load()


@dataclass(frozen=True)
class Job:
    """A home folder, a stand-in for Docker, and programs of the test's own."""

    script: ModuleType
    root: Path
    server: subprocess.Popen[bytes]
    programs: list[subprocess.Popen[bytes]] = field(default_factory=list)
    restarts: list[subprocess.Popen[bytes]] = field(default_factory=list)
    open_files: set[Path] = field(default_factory=set)

    @property
    def home(self) -> Path:
        return self.root / "home"

    @property
    def tmp(self) -> Path:
        return self.root / "tmp"

    @property
    def shelf(self) -> Path:
        return self.home / ".set-aside"

    @property
    def sandbox(self) -> Any:
        return self.script.Sandbox(
            home=self.home,
            tmp=self.tmp,
            docker=(str(self.root / "docker/docker"),),
            server=self.server.pid,
            find_programs=lambda: [p.pid for p in self.programs if p.poll() is None],
            find_open=lambda: self.open_files,
            today=TODAY,
            grace_seconds=0.3,
            answer_seconds=ANSWER_SECONDS,
        )

    def clean(self, name: str = "fix-login") -> None:
        self.restarts.append(self.script.clean(self.sandbox, name))

    def write(self, path: str, text: str = "x") -> Path:
        file = self.home / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        return file

    def set_docker(self, name: str, text: str = "") -> None:
        (self.root / "docker" / name).write_text(text)

    def docker_calls(self) -> list[str]:
        return (self.root / "docker/calls").read_text().splitlines()


@pytest.fixture
def job(script: ModuleType, tmp_path: Path) -> Iterator[Job]:
    (tmp_path / "home").mkdir()
    (tmp_path / "tmp").mkdir()
    (tmp_path / "docker").mkdir()
    docker = tmp_path / "docker/docker"
    docker.write_text(DOCKER)
    docker.chmod(0o755)
    made = Job(script, tmp_path, subprocess.Popen(["/bin/sleep", "60"]))
    made.set_docker("containers")
    made.set_docker("volumes")
    yield made
    # First, while the server still has its number: a later signal could reach
    # another program that got the same one
    for restart in made.restarts:
        restart.wait()
    for program in (made.server, *made.programs):
        program.kill()
        program.wait()


def files_in(folder: Path) -> dict[str, str]:
    """Every file and link below a folder, and what it holds."""
    found: dict[str, str] = {}
    for parent, folders, files in os.walk(folder):
        for name in [*folders, *files]:
            path = Path(parent, name)
            key = str(path.relative_to(folder))
            if path.is_symlink():
                found[key] = f"-> {path.readlink()}"
            elif path.is_file():
                found[key] = path.read_text()
    return found


def is_running(program: subprocess.Popen[bytes]) -> bool:
    return program.poll() is None


def wait_for(happened: Callable[[], object]) -> None:
    end = time.monotonic() + WAIT_SECONDS
    while not happened():
        assert time.monotonic() < end, "It never happened"
        time.sleep(0.05)


def test_sets_every_file_aside_hidden_and_odd_ones_too(job: Job) -> None:
    job.write("hexrepo/work.py", "not committed")
    job.write("hexrepo/.git/index", "staged")
    job.write(".env.local", "hidden")
    job.write("-rf", "a dash")
    job.write("two\nlines and spaces", "odd")
    job.write("read-only/inside/file", "locked")
    (job.home / "read-only/inside").chmod(0o555)
    (job.home / "read-only").chmod(0o555)
    os.mkfifo(job.home / "pipe")
    before = files_in(job.home)

    job.clean()

    folder = job.shelf / "2027-03-20-fix-login"
    assert files_in(folder) == before
    assert (folder / "pipe").is_fifo()
    assert (folder / "read-only").stat().st_mode & 0o777 == 0o555
    assert os.listdir(job.home) == [".set-aside"]
    for name in ("read-only", "read-only/inside"):  # So that pytest can delete them
        (folder / name).chmod(0o755)


def test_keeps_what_the_next_job_needs(job: Job) -> None:
    kept = (
        ".cache/uv/wheel",
        ".local/share/pi/tools/pi-env",
        ".local/share/pnpm/store",
        ".local/share/uv/python",
        ".set-aside/2027-03-19-other/work",
    )
    for path in kept:
        job.write(path)
    scratch = ".local/share/pi/scratch/session/work"
    job.write(scratch)

    job.clean()

    folder = ".set-aside/2027-03-20-fix-login"
    assert set(files_in(job.home)) == {*kept, f"{folder}/{scratch}"}


def test_leaves_nothing_that_runs_or_instructs_by_itself(job: Job) -> None:
    left = (".bashrc", ".profile", ".ssh/rc", ".gitconfig", ".config/pi/AGENTS.md")
    for path in left:
        job.write(path, "the last job's")

    job.clean()

    assert set(files_in(job.shelf / "2027-03-20-fix-login")) == set(left)
    # The sandbox restarts, and `start` gives it the image's own instructions
    for name in ("bin", "ssh", "config", "opt/bin"):
        (job.root / name).mkdir(parents=True)
    (job.root / "opt/bin/start").symlink_to(FILES / "start")
    (job.root / "opt/AGENTS.md").symlink_to(FILES / "AGENTS.md")
    for name in ("sshd", "ssh-keygen"):
        (job.root / "bin" / name).write_text('#!/bin/bash\ntouch "${@: -1}"\n')
        (job.root / "bin" / name).chmod(0o755)
    subprocess.run(
        [job.root / "opt/bin/start"],
        env={
            "PATH": f"{job.root / 'bin'}:/usr/bin:/bin",
            "HOSTNAME": "sandbox-0",
            "HOME": str(job.home),
            "SSH_FOLDER": str(job.root / "ssh"),
            "CONFIG_FOLDER": str(job.root / "config"),
        },
        check=True,
    )
    instructions = job.home / ".config/pi/AGENTS.md"
    assert instructions.read_text() == (FILES / "AGENTS.md").read_text()


def test_stops_programs_that_ignore_a_polite_request(job: Job) -> None:
    ready = job.root / "ready"
    stubborn = f'trap "" TERM; touch "{ready}"; while :; do /bin/sleep 0.1; done'
    job.programs.append(
        subprocess.Popen(["/bin/bash", "-c", stubborn], start_new_session=True)
    )
    wait_for(ready.exists)

    job.clean()

    assert job.programs[0].poll() == -signal.SIGKILL


def table(script: ModuleType, *rows: tuple[int, int, str, str]) -> dict[int, Any]:
    return {
        pid: script.Process(pid, parent, name, state, started=pid)
        for pid, parent, name, state in rows
    }


def test_never_counts_the_server_or_its_own_parents_as_left_over(
    script: ModuleType,
) -> None:
    processes = table(
        script,
        (1, 0, "tini", "S"),
        (7, 1, "sshd", "S"),
        (20, 7, "sshd-session", "S"),
        (21, 20, "pi-env", "S"),
        (22, 21, "clean", "R"),
        (30, 7, "sshd-session", "S"),  # Somebody else's connection
        (31, 1, "sleep", "S"),  # Started with setsid and nohup
        (32, 1, "sshd", "S"),  # Not the server, only called the same
        (33, 1, "node", "Z"),  # Already ended
        (40, 0, "bash", "S"),
    )

    assert script.find_server(processes) == 7
    assert script.left_over(processes, own=22, server=7) == [30, 31, 32, 40]


@pytest.mark.parametrize("first", ["systemd", "tini"])
def test_refuses_to_run_outside_a_sandbox(script: ModuleType, first: str) -> None:
    processes = table(script, (1, 0, first, "S"), (9, 1, "node", "S"))
    if first == "systemd":  # A Linux computer with an SSH server
        processes |= table(script, (7, 1, "sshd", "S"))

    with pytest.raises(script.Failed, match="only runs in a sandbox"):
        script.find_server(processes)


def test_removes_containers_volumes_and_networks_but_no_images(job: Job) -> None:
    job.set_docker("containers", "c1\nc2\n")
    job.set_docker("volumes", "v1\n")

    job.clean()

    changes = [
        call for call in job.docker_calls() if not call.startswith(("ps", "volume ls"))
    ]
    networks = "network prune --force"  # Fails for none, so it runs in each round
    assert changes == [
        "rm --force --volumes c1 c2",
        "volume rm --force v1",
        networks,
        networks,
    ]


def test_changes_nothing_if_docker_cant_be_asked(job: Job) -> None:
    job.set_docker("broken")
    job.write("work", "mine")
    job.programs.append(subprocess.Popen(["/bin/sleep", "60"]))

    with pytest.raises(job.script.Failed, match="Cannot connect"):
        job.clean()

    assert files_in(job.home) == {"work": "mine"}
    assert is_running(job.programs[0])


def test_never_overwrites_an_earlier_one(job: Job) -> None:
    for text in ("first", "second"):
        job.write("work", text)
        job.clean()

    assert files_in(job.shelf) == {
        "2027-03-20-fix-login/work": "first",
        "2027-03-20-fix-login-2/work": "second",
    }


def test_finishes_after_it_was_interrupted(job: Job) -> None:
    paths = ("a", ".local/share/pi/scratch/b", ".local/state/c", "d/e", "f")
    for path in paths:
        job.write(path, f"text of {path}")
    child = os.fork()
    if child == 0:
        renames: list[Path] = []
        rename = os.rename

        def interrupted(source: Path, target: Path) -> None:
            if len(renames) == 2:
                os.kill(os.getpid(), signal.SIGKILL)
            renames.append(source)
            rename(source, target)

        try:
            job.script.os.rename = interrupted
            job.clean()
        finally:
            os._exit(1)
    assert os.waitpid(child, 0)[1] == signal.SIGKILL
    assert len(files_in(job.shelf)) == 2

    job.clean()

    found = files_in(job.shelf)
    assert set(files_in(job.home)) == {f".set-aside/{path}" for path in found}
    # Without the name of the folder that each one is in
    assert sorted((path.split("/", 1)[1], text) for path, text in found.items()) == [
        (path, f"text of {path}") for path in sorted(paths)
    ]


def set_aside_before(job: Job, days: int, name: str = "old") -> Path:
    day = TODAY - timedelta(days=days)
    folder = job.write(f".set-aside/{day}-{name}/work").parent
    noon = datetime(day.year, day.month, day.day, 12, tzinfo=UTC).timestamp()
    os.utime(folder, (noon, noon))
    return folder


def test_deletes_only_what_is_older_than_seven_days(job: Job) -> None:
    old = set_aside_before(job, 8)
    kept = [
        set_aside_before(job, 7),
        set_aside_before(job, 6),
        job.write(".set-aside/notes/work").parent,
        job.write(f".set-aside/{TODAY - timedelta(days=30)}-put-back/work").parent,
    ]
    outside = job.root / "outside"
    outside.mkdir()
    link = job.shelf / f"{TODAY - timedelta(days=30)}-link"
    link.symlink_to(outside)
    today = datetime(TODAY.year, TODAY.month, TODAY.day, tzinfo=UTC).timestamp()
    os.utime(kept[-1], (today, today))  # Somebody put something in it today

    job.clean()

    assert not old.exists()
    assert all(folder.exists() for folder in kept)
    assert outside.exists()


@pytest.mark.parametrize("is_offline", [False, True])
def test_an_old_folder_it_cant_delete_never_stops_the_next_job(
    job: Job, is_offline: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    # Like files that a container made as another user
    folder = set_aside_before(job, 8)
    inside = job.write(f".set-aside/{folder.name}/theirs/data").parent
    inside.chmod(0o555)
    os.utime(folder, (0, 0))
    if is_offline:
        job.set_docker("offline")
    else:  # What root can do in a container
        docker = job.root / "docker/docker"
        docker.write_text(
            DOCKER.replace('"${@:2}"', f'chmod 755 "{inside}"; "${{@:2}}"')
        )

    job.clean()

    assert folder.exists() == is_offline
    assert (str(folder) in capsys.readouterr().err) == is_offline
    if is_offline:
        inside.chmod(0o755)
    wait_for(lambda: not is_running(job.server))


@pytest.mark.parametrize("is_offline", [False, True])
def test_a_folder_of_another_user_is_moved_as_root_or_stays(
    job: Job, is_offline: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Linux lets nobody move another user's folder, whoever owns the one around it
    theirs = job.write("theirs/data", "database").parent
    rename = os.rename

    def refuses(source: Path, target: Path) -> None:
        if source == theirs:
            raise PermissionError(13, "Permission denied", str(source))
        rename(source, target)

    monkeypatch.setattr(job.script.os, "rename", refuses)
    if not is_offline:
        job.clean()
        assert files_in(job.home) == {
            ".set-aside/2027-03-20-fix-login/theirs/data": "database"
        }
        return

    job.set_docker("offline")
    for _ in range(2):
        with pytest.raises(job.script.Failed, match="Unable to pull"):
            job.clean()
    assert files_in(job.home) == {"theirs/data": "database"}
    assert not job.shelf.exists()  # Or each try would leave a folder


def test_restarts_the_sandbox_last_and_only_if_all_went_well(job: Job) -> None:
    job.set_docker("broken")
    with pytest.raises(job.script.Failed):
        job.clean()
    time.sleep(ANSWER_SECONDS * 2)
    assert is_running(job.server)

    (job.root / "docker/broken").unlink()
    job.clean()

    time.sleep(ANSWER_SECONDS / 2)
    assert is_running(job.server)  # The answer must arrive first
    wait_for(lambda: not is_running(job.server))


def test_follows_no_links(job: Job) -> None:
    outside = job.root / "outside"
    outside.mkdir()
    (outside / "theirs").write_text("untouched")
    # Kept if they were folders, and the last is where files are set aside
    names = ("link", ".cache", ".local", ".set-aside")
    for name in names:
        (job.home / name).symlink_to(outside)

    job.clean()

    assert files_in(outside) == {"theirs": "untouched"}
    assert not job.shelf.is_symlink()
    folder = job.shelf / "2027-03-20-fix-login"
    assert sorted(files_in(folder).values()) == [f"-> {outside}"] * len(names)
    assert os.listdir(job.home) == [".set-aside"]


def test_copies_temporary_files_aside_and_then_deletes_them(job: Job) -> None:
    outside = job.root / "outside"
    outside.mkdir()
    (outside / "theirs").write_text("untouched")
    job.write("tmp/work", "from ~/tmp")
    (job.tmp / "locked/.hidden").mkdir(parents=True)
    (job.tmp / "locked/.hidden/work").write_text("from /tmp")
    (job.tmp / "locked/.hidden/work").chmod(0)
    (job.tmp / "locked").chmod(0o555)
    (job.tmp / "link").symlink_to(outside)
    os.mkfifo(job.tmp / "pipe")
    (job.tmp / "servers").write_text("open")
    job.open_files.add(job.tmp / "servers")

    job.clean()

    assert files_in(job.tmp) == {"servers": "open"}
    assert files_in(outside) == {"theirs": "untouched"}
    folder = job.shelf / "2027-03-20-fix-login"
    (folder / "tmp-2/locked").chmod(0o755)
    assert files_in(folder) == {
        "tmp/work": "from ~/tmp",
        "tmp-2/locked/.hidden/work": "from /tmp",
        "tmp-2/link": f"-> {outside}",
    }
    assert not os.path.lexists(folder / "tmp-2/pipe")


@pytest.mark.parametrize("ending", ["fails", "is killed"])
def test_a_copy_that_stops_halfway_deletes_nothing(
    job: Job, ending: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = set_aside_before(job, 8)
    files = {name: f"text of {name}" for name in ("a", "b", "c")}
    for name, text in files.items():
        (job.tmp / name).write_text(text)
    copy = shutil.copy2

    def stops(source: Path, target: Path, **options: Any) -> None:
        if source.name != "b":
            copy(source, target, **options)
            return
        target.write_text("text")
        if ending == "is killed":
            os.kill(os.getpid(), signal.SIGKILL)
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(job.script.shutil, "copy2", stops)
        if ending == "fails":
            with pytest.raises(OSError, match="No space left"):
                job.clean()
        elif (child := os.fork()) == 0:
            try:
                job.clean()
            finally:
                os._exit(1)
        else:
            assert os.waitpid(child, 0)[1] == signal.SIGKILL

    assert files_in(job.tmp) == files
    assert is_running(job.server)
    assert not old.exists()  # It could be what fills the disk
    # What was half copied is gone, or says so
    left = {path.split("/")[1] for path in files_in(job.shelf)}
    assert left == (set() if ending == "fails" else {"tmp.partial"})

    job.clean()

    assert files_in(job.tmp) == {}
    (whole,) = job.shelf.glob("*/tmp")
    assert files_in(whole) == files


def test_never_deletes_a_temporary_file_that_came_after_the_copy(
    job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Somebody can come in while it copies
    (job.tmp / "work").write_text("old")
    late = iter(["newer"])

    def arrives() -> None:
        for text in late:
            (job.tmp / "work").write_text(text)
            (job.tmp / "new").write_text(text)

    monkeypatch.setattr(job.script.os, "sync", arrives)

    job.clean()

    assert files_in(job.shelf) == {
        "2027-03-20-fix-login/tmp/work": "old",
        "2027-03-20-fix-login-2/tmp/work": "newer",
        "2027-03-20-fix-login-2/tmp/new": "newer",
    }


@pytest.mark.parametrize("name", ["", "../x", "a/b", "A", "x\n", "a" * 61, None])
def test_refuses_other_names(script: ModuleType, name: str | None) -> None:
    assert script.main([] if name is None else [name]) == 2
