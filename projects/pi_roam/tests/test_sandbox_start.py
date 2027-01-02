"""Runs the real script that starts a sandbox, with stand-ins for its programs."""

import os
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from rendered import find, render

FILES = Path(__file__).resolve().parents[1] / "image/sandbox"
WAIT_SECONDS = 10
DOMAIN = "agents-1.example.org"  # As in targets/example
# The last argument is the file to write: ssh-keygen ... -f <file>
MAKE_KEY = 'echo key-$RANDOM$RANDOM > "${@: -1}"; echo public > "${@: -1}.pub"'


@dataclass(frozen=True)
class Sandbox:
    root: Path

    @property
    def host_key(self) -> Path:
        return self.root / "ssh/host_key"

    @property
    def previews(self) -> Path:
        return self.root / "home/.local/state/previews"

    @property
    def config(self) -> list[str]:
        return (self.root / "config/config").read_text().splitlines()

    @property
    def settings(self) -> list[str]:
        """What sshd gives each session."""
        (line,) = [line for line in self.config if line.startswith("SetEnv ")]
        return line.replace('"', "").split()[1:]

    def calls(self, name: str) -> list[str]:
        file = self.root / f"{name}.calls"
        return file.read_text().splitlines() if file.exists() else []

    def stand_in(self, name: str, script: str = "") -> None:
        path = self.root / "bin" / name
        calls = self.root / f"{name}.calls"
        path.write_text(f'#!/bin/bash\necho "$@" >> "{calls}"\n{script}\n')
        path.chmod(0o755)

    def start(self, hostname: str = "sandbox-1") -> tuple[int, str]:
        # A file, because the preview goes on after the script and keeps it open
        output = self.root / "output"
        with output.open("w") as file:
            code = subprocess.run(
                [self.root / "opt/bin/start"],
                env={
                    "PATH": f"{self.root / 'bin'}:/usr/bin:/bin",
                    "HOSTNAME": hostname,
                    "PREVIEW_DOMAIN": DOMAIN,
                    "HOME": str(self.root / "home"),
                    "SSH_FOLDER": str(self.root / "ssh"),
                    "KEYS_FOLDER": str(self.root / "keys"),
                    "CONFIG_FOLDER": str(self.root / "config"),
                },
                stdout=file,
                stderr=file,
                timeout=WAIT_SECONDS,
                check=False,
            ).returncode
        return code, output.read_text()


@pytest.fixture
def sandbox(tmp_path: Path) -> Iterator[Sandbox]:
    for name in ("bin", "home", "ssh", "keys", "config", "opt/bin"):
        (tmp_path / name).mkdir(parents=True)
    # Where they are in the image
    (tmp_path / "opt/bin/start").symlink_to(FILES / "start")
    (tmp_path / "opt/AGENTS.md").symlink_to(FILES / "AGENTS.md")
    box = Sandbox(tmp_path)
    box.stand_in("sshd")
    box.stand_in("clean")
    (tmp_path / "opt/bin/clean").symlink_to(tmp_path / "bin/clean")
    box.stand_in("docker")
    box.stand_in("node")
    box.stand_in("ssh-keygen", MAKE_KEY)
    yield box
    for pid in box.calls("pid"):
        os.kill(int(pid), signal.SIGKILL)


def wait_for(happened: Callable[[], object]) -> None:
    end = time.monotonic() + WAIT_SECONDS
    while not happened():
        assert time.monotonic() < end, "It never happened"
        time.sleep(0.05)


def test_keeps_its_host_key_when_it_restarts(sandbox: Sandbox) -> None:
    first, output = sandbox.start()
    assert first == 0, output
    key = sandbox.host_key.read_text()
    sandbox.host_key.chmod(0o660)  # sshd refuses a key that others can read

    second, output = sandbox.start()

    assert second == 0, output
    assert sandbox.host_key.read_text() == key
    assert len(sandbox.calls("ssh-keygen")) == 1
    assert sandbox.host_key.stat().st_mode & 0o777 == 0o600


def test_makes_the_host_key_again_if_it_was_interrupted(sandbox: Sandbox) -> None:
    # sshd doesn't start with half a key, so the sandbox would never come back
    sandbox.stand_in("ssh-keygen", 'echo half > "${@: -1}"; exit 1')
    failed, _ = sandbox.start()
    assert failed != 0
    assert not sandbox.calls("sshd")
    sandbox.stand_in("ssh-keygen", MAKE_KEY)

    code, output = sandbox.start()

    assert code == 0, output
    assert sandbox.host_key.read_text().startswith("key-")


@pytest.mark.parametrize("is_pipe", [False, True], ids=["older", "a pipe"])
def test_replaces_other_instructions(sandbox: Sandbox, is_pipe: bool) -> None:
    instructions = sandbox.root / "home/.config/pi/AGENTS.md"
    instructions.parent.mkdir(parents=True)
    if is_pipe:  # Reading one waits for ever
        os.mkfifo(instructions)
    else:
        instructions.write_text("old")
        instructions.chmod(0o444)

    code, output = sandbox.start()

    assert code == 0, output
    assert instructions.is_file()
    assert instructions.read_text() == (FILES / "AGENTS.md").read_text()


@pytest.mark.parametrize("broken", [".config/pi", ".local/state/previews", "."])
def test_starts_with_a_broken_home_folder(sandbox: Sandbox, broken: str) -> None:
    # Only over SSH can anybody repair it
    assert sandbox.start()[0] == 0
    home = sandbox.root / "home"
    if broken == ".":  # Like a full disk: nothing new can be written
        shutil.rmtree(home / ".config")
        shutil.rmtree(home / ".local")
        home.chmod(0o555)
    else:
        shutil.rmtree(home / broken)
        (home / broken).write_text("a file")

    code, output = sandbox.start()

    home.chmod(0o755)
    assert code == 0, output
    assert len(sandbox.calls("sshd")) == 2
    assert "home folder" in output


@pytest.mark.parametrize("left", ["pipe", "folder"])
def test_writes_its_settings_whatever_the_agent_left_there(
    sandbox: Sandbox, left: str
) -> None:
    # They outlive a restart, and writing to a pipe waits for ever
    config = sandbox.root / "config/config"
    if left == "pipe":
        os.mkfifo(config)
    else:
        (config / "inside").mkdir(parents=True)

    code, output = sandbox.start()

    assert code == 0, output
    assert "PermitUserRC no" in sandbox.config


@pytest.mark.parametrize("ending", ["true", "exit 1"], ids=["works", "fails"])
def test_finishes_a_cleaning_before_anybody_can_come_in(
    sandbox: Sandbox, ending: str
) -> None:
    # Before it makes the new files too, or it would set those aside
    look = f'ls -A "{sandbox.root}/home" "{sandbox.root}/sshd.calls" 2> /dev/null'
    sandbox.stand_in("clean", f'{look} > "{sandbox.root}/seen"\n{ending}')

    code, output = sandbox.start()

    assert code == 0, output
    assert sandbox.calls("clean") == ["--sweep"]
    assert (sandbox.root / "seen").read_text().split() == [f"{sandbox.root}/home:"]
    assert sandbox.calls("sshd")
    assert ("clean it again" in output) == (ending == "exit 1")


def test_accepts_only_its_own_machines_key(sandbox: Sandbox) -> None:
    code, output = sandbox.start("sandbox-1")

    assert code == 0, output
    assert [line for line in sandbox.config if "AuthorizedKeys" in line] == [
        f"AuthorizedKeysFile {sandbox.root / 'keys/sandbox-1'}"
    ]


def test_allows_nothing_but_keys_for_the_one_user(sandbox: Sandbox) -> None:
    code, output = sandbox.start()

    assert code == 0, output
    assert sandbox.calls("sshd") == [f"-D -e -f {sandbox.root / 'config/config'}"]
    assert [line for line in sandbox.config if not line.startswith("SetEnv ")] == [
        "Port 2222",
        f"HostKey {sandbox.host_key}",
        "PidFile none",
        "UsePAM no",
        "PasswordAuthentication no",
        "KbdInteractiveAuthentication no",
        f"AuthorizedKeysFile {sandbox.root / 'keys/sandbox-1'}",
        "StrictModes no",
        "AllowUsers pi",
        "AllowAgentForwarding no",
        "AllowTcpForwarding no",
        "X11Forwarding no",
        "PermitUserRC no",
        "Subsystem sftp internal-sftp",
    ]


def test_gives_sessions_this_sandboxs_address_only(sandbox: Sandbox) -> None:
    code, output = sandbox.start("sandbox-1")

    assert code == 0, output
    assert sandbox.settings == [
        "DOCKER_HOST=unix:///run/docker-agent/docker.sock",
        "SANDBOX_URLS=https://sandbox-pi-2.agents-1.example.org",
        "SANDBOX_FIRST_PORT=8101",
        f"SANDBOX_STATE={sandbox.previews}",
        "OPEN_PR_SOCKET=/run/open-pr/socket",
        f"PATH=/opt/sandbox/bin:{sandbox.root / 'bin'}:/usr/bin:/bin",
        "SHLVL=1",
    ]


def test_the_address_is_the_one_that_leads_here(sandbox: Sandbox) -> None:
    manifests = render(target="example")
    for index in range(5):
        code, output = sandbox.start(f"sandbox-{index}")
        assert code == 0, output
        ingress = find(manifests, "Ingress", f"preview-{index + 1}")

        address = f"https://{ingress['spec']['rules'][0]['host']}"

        assert f"SANDBOX_URLS={address}" in sandbox.settings


@pytest.mark.parametrize("ending", ["exec sleep 60", "exit 1"], ids=["hangs", "fails"])
def test_brings_a_preview_back_without_waiting_for_it(
    sandbox: Sandbox, ending: str
) -> None:
    script = sandbox.previews / "sandbox.mjs"
    script.parent.mkdir(parents=True)
    script.touch()
    # The preview needs the same settings as the session that started it
    record = f'echo "$SANDBOX_URLS $SANDBOX_STATE" > "{sandbox.root}/settings.calls"'
    hangs = f'echo $$ > "{sandbox.root}/pid.calls"' if "sleep" in ending else ""
    sandbox.stand_in("node", f"{hangs}\n{record}\n{ending}")

    code, output = sandbox.start("sandbox-0")

    assert code == 0, output
    assert sandbox.calls("sshd")
    wait_for(lambda: sandbox.calls("settings"))
    assert sandbox.calls("node") == [f"{script} restore"]
    assert sandbox.calls("settings") == [
        f"https://sandbox-pi-1.{DOMAIN} {sandbox.previews}"
    ]


def test_brings_a_preview_back_once_docker_has_started(sandbox: Sandbox) -> None:
    # They start together, and a preview of `docker compose up` failed for good
    (sandbox.root / "home/.local/state/previews").mkdir(parents=True)
    (sandbox.previews / "sandbox.mjs").touch()
    is_ready = f'test "$(wc -l < "{sandbox.root}/docker.calls")" -ge 2'
    sandbox.stand_in("docker", is_ready)
    sandbox.stand_in("node", f'{is_ready} && echo yes > "{sandbox.root}/ready.calls"')

    code, output = sandbox.start()

    assert code == 0, output
    wait_for(lambda: sandbox.calls("node"))
    wait_for(lambda: sandbox.calls("ready"))


def test_refuses_a_name_without_a_number(sandbox: Sandbox) -> None:
    code, output = sandbox.start("sandbox")

    assert code == 1
    assert "sandbox" in output
    assert not sandbox.calls("sshd")
