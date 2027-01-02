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
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

FILES = Path(__file__).resolve().parents[1] / "image/sandbox"
TODAY = date(2099, 3, 20)  # Every file that a test makes looks old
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
    def ssh(self) -> Path:
        return self.root / "ssh"

    @property
    def shelf(self) -> Path:
        return self.home / ".set-aside"

    @property
    def sandbox(self) -> Any:
        return self.script.Sandbox(
            home=self.home,
            scratch=(
                self.script.Scratch(self.tmp),
                self.script.Scratch(self.root / "shm"),
                self.script.Scratch(self.ssh, self.script.SSH_KEEPS),
            ),
            marks=self.ssh,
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

    def sweep(self) -> None:
        self.script.sweep(self.sandbox)

    def is_unfinished(self) -> bool:
        return bool(self.script.is_unfinished(self.ssh))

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
    for name in ("home", "tmp", "shm", "ssh", "docker"):
        (tmp_path / name).mkdir()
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


def dies(job: Job, when: Callable[[], None], run: Callable[[], None]) -> None:
    """Runs it in a child that `when` prepares to kill itself. A child can't restart
    anything: nobody would wait for it, and its signal could reach a stranger."""
    child = os.fork()
    if child == 0:
        try:
            vars(job.script)["restart"] = lambda sandbox: None
            when()
            run()
        finally:
            os._exit(1)
    assert os.waitpid(child, 0)[1] == signal.SIGKILL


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

    folder = job.shelf / "2099-03-20-fix-login"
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
        ".set-aside/2099-03-19-other/work",
    )
    for path in kept:
        job.write(path)
    scratch = ".local/share/pi/scratch/session/work"
    job.write(scratch)

    job.clean()

    folder = ".set-aside/2099-03-20-fix-login"
    assert set(files_in(job.home)) == {*kept, f"{folder}/{scratch}"}


def test_leaves_nothing_that_runs_or_instructs_by_itself(job: Job) -> None:
    left = (".bashrc", ".profile", ".ssh/rc", ".gitconfig", ".config/pi/AGENTS.md")
    for path in left:
        job.write(path, "the last job's")

    job.clean()

    assert set(files_in(job.shelf / "2099-03-20-fix-login")) == set(left)
    # The sandbox restarts, and `start` gives it the image's own instructions
    for name in ("bin", "config", "opt/bin"):
        (job.root / name).mkdir(parents=True)
    (job.root / "opt/bin/start").symlink_to(FILES / "start")
    (job.root / "opt/AGENTS.md").symlink_to(FILES / "AGENTS.md")
    for name in ("sshd", "ssh-keygen"):
        (job.root / "bin" / name).write_text('#!/bin/bash\ntouch "${@: -1}"\n')
        (job.root / "bin" / name).chmod(0o755)
    (job.root / "opt/bin/clean").symlink_to("/usr/bin/true")
    subprocess.run(
        [job.root / "opt/bin/start"],
        env={
            "PATH": f"{job.root / 'bin'}:/usr/bin:/bin",
            "HOSTNAME": "sandbox-0",
            "PREVIEW_DOMAIN": "example.com",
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
        pid: script.Process(pid, parent, name, state, 1, pid, pid)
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
    # Each one, and the group it could have started more in
    assert script.left_over(processes, own=22, server=7) == [
        *(30, 31, 32, 40),
        *(-40, -32, -31, -30),
    ]


def test_counts_a_program_whose_first_thread_ended(
    script: ModuleType, tmp_path: Path
) -> None:
    # It looks like one that has ended, except for the number of threads
    rest = "Z 1 31 31 0 -1 4 0 0 0 0 0 0 0 0 20 0 {threads} 0 9000 0"
    for pid, threads in ((31, 2), (33, 1)):
        (tmp_path / str(pid)).mkdir()
        text = f"{pid} (a (b) c) {rest.format(threads=threads)}\n"
        (tmp_path / str(pid) / "stat").write_text(text)

    processes = script.read_processes(tmp_path)

    assert script.left_over(processes, own=22, server=7) == [31, -31]


def test_never_signals_a_group_that_it_shares(script: ModuleType) -> None:
    # Group -1 would be every process there is
    processes = {
        pid: script.Process(pid, parent, name, "S", 1, group, pid)
        for pid, parent, name, group in (
            (1, 0, "tini", 1),
            (7, 1, "sshd", 7),
            (22, 7, "clean", 22),
            (23, 1, "job", 22),
            (24, 1, "job", 1),
            (25, 0, "job", 0),
        )
    }

    assert script.left_over(processes, own=22, server=7) == [23, 24, 25]


def test_looks_again_for_a_program_that_slipped_through(job: Job) -> None:
    # One that forks and ends at once can be missing from a reading
    program = subprocess.Popen(["/bin/sleep", "60"])
    job.programs.append(program)
    readings = iter([[], [], [], [program.pid]])
    sandbox = replace(job.sandbox, find_programs=lambda: next(readings, []))

    job.script.stop_programs(sandbox)

    assert program.wait(WAIT_SECONDS) == -signal.SIGKILL


def test_fails_if_a_program_doesnt_stop(
    job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = subprocess.Popen(["/bin/sleep", "60"])
    job.programs.append(program)
    monkeypatch.setattr(job.script, "STOP_SECONDS", 0.2)
    # Never waited for here, so its number stays its own
    sandbox = replace(job.sandbox, find_programs=lambda: [program.pid])
    job.write("work", "mine")

    with pytest.raises(job.script.Failed, match="don't stop"):
        job.script.clean(sandbox, "fix-login")

    assert files_in(job.home) == {"work": "mine"}
    assert job.is_unfinished()


def test_fails_if_files_keep_coming(job: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    def comes_back(sandbox: Any) -> bool:
        job.write("again")
        return False

    monkeypatch.setattr(job.script, "empty_docker", comes_back)

    with pytest.raises(job.script.Failed, match="keep coming"):
        job.clean()

    assert is_running(job.server)
    assert job.is_unfinished()


def test_only_one_cleans_at_a_time(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(script, "LOCK_SECONDS", 0.2)
    lock = script.take_lock()
    try:
        assert script.is_unfinished(tmp_path)
        with pytest.raises(script.Failed, match="still running"):
            script.take_lock()
    finally:
        os.close(lock)
    assert not script.is_unfinished(tmp_path)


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
        "2099-03-20-fix-login/work": "first",
        "2099-03-20-fix-login-2/work": "second",
    }


def test_finishes_after_it_was_interrupted(job: Job) -> None:
    paths = ("a", ".local/share/pi/scratch/b", ".local/state/c", "d/e", "f")
    for path in paths:
        job.write(path, f"text of {path}")

    def stops_after_two() -> None:
        renames: list[Path] = []
        rename = os.rename

        def interrupted(source: Path, target: Path) -> None:
            if len(renames) == 2:
                os.kill(os.getpid(), signal.SIGKILL)
            renames.extend([source] if source.is_relative_to(job.home) else [])
            rename(source, target)

        job.script.os.rename = interrupted

    dies(job, stops_after_two, job.clean)
    assert len(files_in(job.shelf)) == 2
    # It isn't clean, and a restart now must not go on by itself: containers may
    # still be there, or the session was restored
    assert job.is_unfinished()
    before = files_in(job.home)
    job.sweep()
    assert files_in(job.home) == before
    assert job.is_unfinished()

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
        job.write(f".set-aside/{TODAY - timedelta(days=30)}-edited/a/b/work").parents[
            2
        ],
    ]
    outside = job.root / "outside"
    outside.mkdir()
    link = job.shelf / f"{TODAY - timedelta(days=30)}-link"
    link.symlink_to(outside)
    today = datetime(TODAY.year, TODAY.month, TODAY.day, tzinfo=UTC).timestamp()
    os.utime(kept[-2], (today, today))  # Somebody put something in it today
    os.utime(kept[-1] / "a/b/work", (today, today))  # Or edited a file there
    future = datetime(2300, 1, 1, tzinfo=UTC).timestamp()
    os.utime(old / "work", (future, future))  # Or it would stay for ever
    job.write(f".set-aside/{old.name}/locked/work").parent.chmod(0o555)
    job.shelf.chmod(0)

    job.clean()

    assert not old.exists()
    assert all(folder.exists() for folder in kept)
    assert outside.exists()


@pytest.mark.parametrize("is_offline", [False, True])
def test_an_old_folder_it_cant_delete_never_stops_the_next_job(
    job: Job,
    is_offline: bool,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = set_aside_before(job, 8)

    def refuses(path: Path) -> None:
        # Like files that a container made as another user
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(job.script.shutil, "rmtree", refuses)
    if is_offline:
        job.set_docker("offline")

    job.clean()

    assert folder.exists() == is_offline
    assert (str(folder) in capsys.readouterr().err) == is_offline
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
            ".set-aside/2099-03-20-fix-login/theirs/data": "database"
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
    folder = job.shelf / "2099-03-20-fix-login"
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
    (job.tmp / "held").mkdir()
    (job.tmp / "held/work").write_text("in an open folder")
    job.open_files.update({job.tmp / "servers", job.tmp / "held"})
    (job.root / "shm/work").write_text("from /dev/shm")
    (job.ssh / "host_key").write_text("key")
    (job.ssh / "work").write_text("beside the key")

    job.clean()

    assert files_in(job.tmp) == {"servers": "open"}
    assert (job.tmp / "held").is_dir()
    assert files_in(job.root / "shm") == {}
    assert set(files_in(job.ssh)) == {"host_key", "cleaned"}
    assert files_in(outside) == {"theirs": "untouched"}
    folder = job.shelf / "2099-03-20-fix-login"
    (folder / "tmp-2/locked").chmod(0o755)
    assert files_in(folder) == {
        "tmp/work": "from ~/tmp",
        "tmp-2/locked/.hidden/work": "from /tmp",
        "tmp-2/link": f"-> {outside}",
        "tmp-2/held/work": "in an open folder",
        "shm/work": "from /dev/shm",
        "ssh/work": "beside the key",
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
        else:
            dies(job, lambda: None, job.clean)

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
        for text in late if list(job.shelf.glob("*/tmp.partial")) else ():
            (job.tmp / "work").write_text(text)
            (job.tmp / "new").write_text(text)

    monkeypatch.setattr(job.script.os, "sync", arrives)

    job.clean()

    assert files_in(job.shelf) == {
        "2099-03-20-fix-login/tmp/work": "old",
        "2099-03-20-fix-login/later/tmp/work": "newer",
        "2099-03-20-fix-login/later/tmp/new": "newer",
    }


def test_a_write_error_after_the_copy_deletes_nothing(
    job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    (job.tmp / "work").write_text("mine")
    copied: list[Path] = []

    def fails(file: int) -> None:
        copied.extend(job.shelf.glob("**/tmp.partial/work"))
        raise OSError(5, "Input/output error")

    with monkeypatch.context() as patch:
        patch.setattr(job.script.os, "fsync", fails)
        with pytest.raises(OSError, match="Input/output"):
            job.script.set_aside(job.sandbox, job.write(".set-aside/x/y").parent)

    assert copied
    assert files_in(job.tmp) == {"work": "mine"}


def leave_everywhere(job: Job, text: str) -> dict[str, str]:
    job.write("work", text)
    job.write(".config/late", text)
    (job.tmp / "work").write_text(text)
    (job.root / "shm/work").write_text(text)
    return {name: text for name in (".config/late", "shm/work", "tmp/work", "work")}


def everything(job: Job) -> list[dict[str, str]]:
    return [files_in(folder) for folder in (job.home, job.tmp, job.root / "shm")]


def test_a_restart_in_the_middle_of_a_job_moves_nothing(job: Job) -> None:
    # Even in a sandbox that was cleaned before
    job.write("earlier")
    job.clean("before")
    job.sweep()
    leave_everywhere(job, "at work")
    before = everything(job)

    job.sweep()

    assert everything(job) == before
    assert not job.is_unfinished()


def test_the_restart_takes_what_came_after_the_answer(job: Job) -> None:
    first = leave_everywhere(job, "early")
    job.clean()
    late = leave_everywhere(job, "late")
    assert job.is_unfinished()

    job.sweep()

    folder = job.shelf / "2099-03-20-fix-login"
    assert files_in(folder) == first | {f"later/{k}": v for k, v in late.items()}
    assert everything(job)[1:] == [{}, {}]
    assert os.listdir(job.home) == [".set-aside"]
    assert not job.is_unfinished()


def test_an_answer_that_cant_be_given_doesnt_count(
    job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The connection dropped, so nothing restarts, and the session can be restored
    def fails(*arguments: Any, **options: Any) -> None:
        raise BrokenPipeError(32, "Broken pipe")

    with monkeypatch.context() as patch:
        patch.setattr(job.script, "print", fails, raising=False)
        with pytest.raises(BrokenPipeError):
            job.clean()
    job.write("restored", "at work")

    job.sweep()

    assert files_in(job.home) == {"restored": "at work"}
    assert job.is_unfinished()


@pytest.mark.parametrize("ending", ["fails", "is killed"])
def test_the_next_clean_finishes_a_sweep_that_stopped(
    job: Job, ending: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    job.clean()
    late = leave_everywhere(job, "late")

    def stops(*arguments: Any, **options: Any) -> None:
        if ending == "is killed":
            os.kill(os.getpid(), signal.SIGKILL)
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(job.script.shutil, "copy2", stops)
        if ending == "is killed":
            dies(job, lambda: None, job.sweep)
        else:
            with pytest.raises(OSError, match="No space left"):
                job.sweep()
    assert job.is_unfinished()
    # The session can be restored now, so another restart must leave it alone
    job.write("restored", "at work")
    before = everything(job)
    job.sweep()
    assert everything(job) == before
    assert job.is_unfinished()

    job.clean()
    job.sweep()

    assert not job.is_unfinished()
    assert os.listdir(job.home) == [".set-aside"]
    saved = files_in(job.shelf)
    for path in (*late, "restored"):
        assert [name for name in saved if name.endswith(f"/{path}")], path


@pytest.mark.parametrize(
    "text",
    ["", "x", "../../tmp", "notes", "2099-03-20-gone", "2099-99-99-x", None, "a pipe"],
)
def test_a_false_mark_does_nothing(job: Job, text: str | None) -> None:
    job.write(".set-aside/notes/old")
    job.write(".set-aside/2099-99-99-x/old")
    leave_everywhere(job, "at work")
    mark = job.ssh / "cleaned"
    if text is None:
        mark.mkdir()
    elif text == "a pipe":  # Reading one waits for ever
        os.mkfifo(mark)
    else:
        mark.write_text(f"{text}\n")
    before = everything(job)

    job.sweep()

    assert everything(job) == before
    # And the next cleaning isn't stopped by it
    job.clean()
    job.sweep()
    assert not job.is_unfinished()


@pytest.mark.parametrize("name", ["", "../x", "a/b", "A", "x\n", "a" * 61, None])
def test_refuses_other_names(script: ModuleType, name: str | None) -> None:
    assert script.main([] if name is None else [name]) == 2
