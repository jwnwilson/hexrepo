"""What Terraform makes for a target: its server, DNS records and login."""

import json
import os
import re
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest

KUBE = Path(__file__).resolve().parents[2] / "raspberry_kube"
SECRET = "made-up-secret-that-nobody-may-see"
SERVER = {
    "address": "8.8.4.4",
    "ssh_user": "ubuntu",
    "blocked_addresses": ["169.254.42.42"],
}
LOGIN = {
    "domain": "acme.eu.auth0.com",
    "client_id": "roam-id",
    "client_secret": SECRET,
}
LOGINS = {"roam": LOGIN, "rancher": {**LOGIN, "client_id": "rancher-id"}}


@pytest.fixture
def target(tmp_path: Path) -> Path:
    """One that Terraform makes completely, with a Terraform that only takes notes."""
    folder = tmp_path / "acme"
    shutil.copytree(KUBE / "targets/example", folder)
    (folder / "inventory.yaml").unlink()
    settings = folder / "target.env"
    text = settings.read_text()
    for name, value in (("PROVIDER", "scaleway"), ("DNS", "scaleway")):
        text = re.sub(f"(?m)^{name}=.*", f"{name}={value}", text)
    settings.write_text(re.sub("(?m)^AUTH=.*", "AUTH=auth0", text))
    (folder / "accounts.env").write_text(f"# Private\nSCW_SECRET_KEY={SECRET}\n")

    programs = tmp_path / "bin"
    programs.mkdir()
    for name in ("kubectl", "terraform"):
        file = programs / name
        file.write_text(
            f"""#!/bin/bash
echo "{name} $*" >> "{tmp_path}/calls"
env > "{tmp_path}/environment-of-{name}"
if [[ "$*" == *"output -json"* ]]; then cat "{tmp_path}/outputs"; fi
if [[ -n "${{FAILS_AT-}}" && "$*" == *"$FAILS_AT"* ]]; then exit 1; fi
"""
        )
        file.chmod(0o755)
    (tmp_path / "calls").write_text("")
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh/work.pub").write_text("ssh-ed25519 AAAA\n")
    (tmp_path / ".ssh/work").write_text("private")
    settings.write_text(settings.read_text() + "\nSSH_KEY=~/.ssh/work.pub\n")
    return folder


def run(target: Path, *command: str, answer: str = "", **env: str) -> tuple[int, str]:
    done = subprocess.run(
        command,
        cwd=KUBE,
        env={
            "HOME": str(target.parent),
            "PATH": f"{target.parent}/bin:{os.environ['PATH']}",
            "TARGET": str(target),
            **env,
        },
        input=answer,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return done.returncode, done.stdout + done.stderr


def outputs(target: Path, values: Mapping[str, object]) -> None:
    text = json.dumps({name: {"value": value} for name, value in values.items()})
    (target.parent / "outputs").write_text(text)


def made(target: Path, *names: str) -> None:
    """Terraform's own notes of what exists, by part and provider."""
    (target / "terraform").mkdir(exist_ok=True)
    for name in names:
        resource: dict[str, object] = {
            "mode": "managed",
            "type": "some_machine",
            "name": "server" if name.startswith("server") else "other",
            "instances": [{}],
        }
        state = target / "terraform" / f"{name}.tfstate"
        state.write_text(json.dumps({"resources": [resource]}))


def calls(target: Path) -> list[str]:
    return (target.parent / "calls").read_text().splitlines()


def test_a_new_servers_address_reaches_the_next_steps(target: Path) -> None:
    outputs(target, SERVER)

    code, output = run(target, "scripts/server.sh")

    assert code == 0, output
    inventory = (target / "inventory.yaml").read_text()
    assert "ansible_user: ubuntu" in inventory
    assert "factory-01:\n          ansible_host: 8.8.4.4" in inventory
    assert f'private_key_file: "{target.parent}/.ssh/work"' in inventory
    _, address = run(target, "scripts/entry-address.sh")
    assert address == "8.8.4.4\n"
    _, blocked = run(target, "scripts/on-target.sh", "printenv", "BLOCKED_ADDRESSES")
    assert blocked.split() == ["169.254.42.42"]


@pytest.mark.parametrize(
    "wrong",
    [
        {"address": "8.8.4.4\nADMIN_ADDRESSES=8.0.0.0/8"},
        {"ssh_user": "root\n  hosts: {}"},
        {"blocked_addresses": ["$(id)"]},
    ],
)
def test_an_unusable_answer_changes_no_file(
    target: Path, wrong: dict[str, object]
) -> None:
    outputs(target, {**SERVER, **wrong})

    code, _ = run(target, "scripts/server.sh")

    assert code != 0
    assert not (target / "server.env").exists()
    assert not (target / "inventory.yaml").exists()


def test_login_saves_the_secrets_and_shows_none(target: Path) -> None:
    outputs(target, {"logins": LOGINS})
    roam = target / ".env.roam"
    roam.write_text("ANTHROPIC_API_KEY=kept\nAUTH0_DOMAIN=old.example.com\n")

    code, output = run(target, "scripts/login.sh")

    assert code == 0, output
    assert SECRET not in output
    assert roam.read_text().splitlines() == [
        "ANTHROPIC_API_KEY=kept",
        "AUTH0_DOMAIN=acme.eu.auth0.com",
        "OAUTH2_PROXY_CLIENT_ID=roam-id",
        f"OAUTH2_PROXY_CLIENT_SECRET={SECRET}",
    ]
    rancher = target / "rancher-login.env"
    assert "CLIENT_ID=rancher-id" in rancher.read_text()
    assert [file.stat().st_mode & 0o777 for file in (roam, rancher)] == [0o600] * 2


def test_login_refuses_an_account_that_cannot_read_secrets(target: Path) -> None:
    """Auth0 then answers with an empty one, and without an error."""
    outputs(target, {"logins": {**LOGINS, "rancher": {**LOGIN, "client_secret": ""}}})
    (target / ".env.roam").write_text("OAUTH2_PROXY_CLIENT_SECRET=kept\n")

    code, output = run(target, "scripts/login.sh")

    assert code != 0
    assert "permission" in output
    assert (target / ".env.roam").read_text() == "OAUTH2_PROXY_CLIENT_SECRET=kept\n"


def test_only_terraform_gets_the_accounts_and_its_state_stays_private(
    target: Path,
) -> None:
    code, output = run(target, "scripts/terraform.sh", "auth", "plan")

    assert code == 0, output
    assert SECRET not in output
    given = (target.parent / "environment-of-terraform").read_text()
    assert f"SCW_SECRET_KEY={SECRET}" in given
    assert f"TF_DATA_DIR={target.resolve()}/terraform/auth-auth0" in given
    assert f"path={target.resolve()}/terraform/auth-auth0.tfstate" in calls(target)[0]
    run(target, "scripts/on-target.sh", "kubectl", "version")
    assert SECRET not in (target.parent / "environment-of-kubectl").read_text()


def test_home_never_uses_these(target: Path) -> None:
    code, _ = run(target, "scripts/terraform.sh", "server", "destroy", TARGET="home")

    assert code != 0
    assert calls(target) == []


@pytest.mark.parametrize("provider", ["scaleway", "existing"])
def test_down_deletes_what_was_made_and_the_server_first(
    target: Path, provider: str
) -> None:
    """Also if the settings have changed since."""
    made(target, "auth-auth0", "dns-scaleway", "server-scaleway")
    (target / "server.env").write_text("ADDRESS=8.8.4.4\n")
    settings = target / "target.env"
    text = re.sub("(?m)^PROVIDER=.*", f"PROVIDER={provider}", settings.read_text())
    settings.write_text(text)

    code, output = run(target, "scripts/down.sh", answer="acme\n")

    assert code == 0, output
    found = [re.search(r"tf/(\w+)/\w+ destroy", call) for call in calls(target)]
    assert [one[1] for one in found if one] == ["server", "dns", "auth"]
    assert not (target / "server.env").exists()


def test_down_remembers_a_server_that_it_could_not_delete(target: Path) -> None:
    made(target, "server-scaleway")
    (target / "server.env").write_text("ADDRESS=8.8.4.4\n")

    code, output = run(target, "scripts/down.sh", answer="acme\n", FAILS_AT="destroy")

    assert code != 0
    assert "costs money" in output
    assert (target / "server.env").exists()


def test_a_server_whose_installation_failed_is_not_forgotten(target: Path) -> None:
    made(target, "server-scaleway")

    code, output = run(target, "scripts/server.sh", FAILS_AT="apply")

    assert code != 0
    assert "costs money" in output
    given = (target.parent / "environment-of-terraform").read_text()
    assert "TF_VAR_exists=true" in given
    # For a provider that has a firewall of its own
    assert 'TF_VAR_admin_addresses=["198.51.100.7/32", "203.0.113.0/24"]' in given


def test_another_provider_waits_until_the_first_server_is_gone(target: Path) -> None:
    made(target, "server-another")

    code, output = run(target, "scripts/terraform.sh", "server", "apply")

    assert code != 0
    assert "make down" in output
    assert calls(target) == []


def test_accounts_never_come_from_the_callers_shell(target: Path) -> None:
    (target / "accounts.env").write_text('SCW_ACCESS_KEY="mine"\nSCW_SECRET_KEY=\n')

    run(target, "scripts/terraform.sh", "auth", "plan", SCW_SECRET_KEY="another")

    given = (target.parent / "environment-of-terraform").read_text().splitlines()
    assert [one for one in given if one.startswith("SCW_")] == ["SCW_ACCESS_KEY=mine"]


@pytest.mark.parametrize(
    ("part", "expected"),
    [("server", {"address", "ssh_user", "blocked_addresses"}), ("auth", {"logins"})],
)
def test_every_provider_gives_the_same_answers(part: str, expected: set[str]) -> None:
    """So that a new one needs no change to the scripts."""
    folders = [one for one in (KUBE / "infra/tf" / part).iterdir() if one.is_dir()]

    assert folders
    for folder in folders:
        text = "".join(file.read_text() for file in folder.glob("*.tf"))
        assert set(re.findall(r'(?m)^output "(\w+)"', text)) == expected, folder
        # Or all targets share one state, and deleting one deletes the others
        assert re.search(r'(?m)^ +backend "local" \{\}', text), folder
        assert (folder / ".terraform.lock.hcl").exists()
        if part == "server":
            # Only the machine, or an address alone would count as one that costs money
            assert len(re.findall(r'(?m)^resource "\w+" "server"', text)) == 1, folder


@pytest.mark.parametrize("fails_at", ["wait pod roam-0", "apply -f", "exec backup"])
def test_a_failed_backup_starts_pi_roam_again_and_leaves_no_copy(
    target: Path, fails_at: str
) -> None:
    kubectl = target.parent / "bin/kubectl"
    kubectl.write_text(kubectl.read_text() + 'echo "some/image"\n')

    code, output = run(
        target, "scripts/backup.sh", "save", answer="acme\n", FAILS_AT=fails_at
    )

    assert code != 0, output
    assert "scale statefulset roam --replicas=1" in calls(target)[-1]
    assert list((target.parent / "cluster-backups").rglob("*.tar.gz")) == []


def test_a_backup_says_when_pi_roam_stays_stopped(target: Path) -> None:
    kubectl = target.parent / "bin/kubectl"
    kubectl.write_text(kubectl.read_text() + 'echo "some/image"\n')

    code, output = run(
        target, "scripts/backup.sh", "save", answer="acme\n", FAILS_AT="--replicas=1"
    )

    assert code != 0
    assert "still stopped" in output


def test_restore_refuses_a_file_that_is_no_backup(target: Path) -> None:
    other = target.parent / "other.tar.gz"
    subprocess.run(["tar", "-czf", other, "-C", target, "target.env"], check=True)

    code, output = run(
        target, "scripts/backup.sh", "restore", str(other), answer="acme\n"
    )

    assert code != 0
    assert "whole backup" in output
    assert calls(target) == []
