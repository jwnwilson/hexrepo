"""One set of commands serves every cluster, so each must know which one it changes."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECTS = Path(__file__).resolve().parents[2]
KUBE = PROJECTS / "raspberry_kube"
EXAMPLE = KUBE / "targets/example"
# Read by every cluster. OpenHands' own manifests are only for home
SHARED = (
    "pi_roam/infra/app",
    "pi_roam/image",
    "pi_roam/plugin",
    "pi_roam/scripts",
    "raspberry_kube/infra/nodes",
    "raspberry_kube/infra/platform",
    "raspberry_kube/infra/traefik",
    "raspberry_kube/scripts",
    "openhands/src/harness_helper",
)
HOMES_OWN = (
    "raspberry_kube/infra/nodes/inventory.example.yaml",
    "raspberry_kube/scripts/agent-access-verify.sh",
)


@pytest.fixture
def target(tmp_path: Path) -> Path:
    folder = tmp_path / "acme"
    shutil.copytree(EXAMPLE, folder)
    return folder


def run(
    folder: Path, *command: str, answer: str = "", **env: str
) -> tuple[int, str, str]:
    """With stand-ins that only write down how they were called."""
    programs = folder / "bin"
    programs.mkdir(exist_ok=True)
    for name in ("kubectl", "helm", "uvx", "ssh", "aws", "terraform", "docker"):
        text = f'#!/bin/bash\necho "{name} [${{KUBECONFIG-}}] $*" >> "{folder}/calls"\n'
        (programs / name).write_text(text + 'echo "${NODE_SAYS-}"\n')
        (programs / name).chmod(0o755)
    (folder / "calls").write_text("")
    done = subprocess.run(
        command,
        cwd=KUBE,
        env={"HOME": str(folder), "PATH": f"{programs}:{os.environ['PATH']}", **env},
        input=answer,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return done.returncode, done.stdout + done.stderr, (folder / "calls").read_text()


@pytest.mark.parametrize("command", ["up", "down"])
def test_what_changes_a_whole_cluster_never_guesses_which(
    tmp_path: Path, command: str
) -> None:
    code, output, calls = run(tmp_path, "make", command, answer="new-cluster\nhome\n")

    assert code != 0
    assert "Say which cluster" in output
    assert calls == ""


@pytest.mark.parametrize(
    ("protected", "answer"), [("true", "acme\n"), ("false", "another\n")]
)
def test_down_needs_an_unprotected_target_and_its_name(
    tmp_path: Path, target: Path, protected: str, answer: str
) -> None:
    settings = target / "target.env"
    text = re.sub("PROTECTED=.*", f"PROTECTED={protected}", settings.read_text())
    settings.write_text(text)

    code, output, calls = run(
        tmp_path, "make", "down", f"TARGET={target}", answer=answer
    )

    assert code != 0
    assert "othing was changed" in output
    assert calls == ""


def test_down_always_refuses_home(tmp_path: Path) -> None:
    code, _, calls = run(tmp_path, "make", "down", "TARGET=home", answer="home\n")

    assert code != 0
    assert calls == ""


def test_the_machines_get_their_own_targets_settings(
    tmp_path: Path, target: Path
) -> None:
    def settings(*arguments: str, answer: str) -> tuple[dict[str, object], str]:
        code, output, calls = run(
            tmp_path,
            *("make", "nodes-apply", *arguments),
            answer=answer,
            INVENTORY=str(EXAMPLE / "inventory.yaml"),
        )
        assert code == 0, output
        found = re.search(r"-i (\S+) -e (\{.*\}) playbook", calls)
        assert found
        return json.loads(found[2]), found[1]

    home, inventory = settings(answer="new-cluster\n")
    # Never the login of the cluster that is running
    assert home == {
        "kubeconfig": f"{tmp_path}/.kube/new-cluster.yaml",
        "agent_node": "desktop-worker-01",
    }

    other, inventory = settings(f"TARGET={target}", answer="acme\n")
    folder = target.resolve()
    assert inventory == f"{folder}/inventory.yaml"
    assert other == {
        "kubeconfig": f"{folder}/kubeconfig.yaml",
        "agent_node": "factory-01",
        "firewall_addresses": ["198.51.100.7/32", "203.0.113.0/24"],
    }


@pytest.mark.parametrize(
    ("addresses", "expected"),
    [
        ("InternalIP 8.8.4.4", "8.8.4.4"),
        ("InternalIP 10.0.0.4\nExternalIP 8.8.8.8", "8.8.8.8"),
        ("InternalIP 10.0.0.4", None),
        ("", None),
    ],
)
def test_dns_only_gets_a_public_address(
    tmp_path: Path, target: Path, addresses: str, expected: str | None
) -> None:
    code, output, _ = run(
        tmp_path, "scripts/entry-address.sh", TARGET=str(target), NODE_SAYS=addresses
    )

    assert (code == 0) is (expected is not None)
    if expected:
        assert output == f"{expected}\n"


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("ADMIN_ADDRESSES", '""'),
        ("ADMIN_ADDRESSES", "0.0.0.0/0"),
        ("ADMIN_ADDRESSES", "8.8.8.8"),
        ("PROVIDER", "nowhere"),
        ("PROTECTED", "no"),
    ],
)
def test_refuses_a_setting_that_is_wrong_or_opens_everything(
    tmp_path: Path, target: Path, setting: str, value: str
) -> None:
    settings = target / "target.env"
    text = re.sub(f"{setting}=.*", f"{setting}={value}", settings.read_text())
    settings.write_text(text)

    code, output, _ = run(tmp_path, "scripts/on-target.sh", "true", TARGET=str(target))

    assert code != 0
    assert setting in output


@pytest.mark.parametrize("command", ["temporal-down", "agent-access-off", "dns-apply"])
def test_commands_for_home_refuse_another_target(
    tmp_path: Path, target: Path, command: str
) -> None:
    """They use the usual login, so they would change home instead."""
    code, output, calls = run(tmp_path, "make", command, f"TARGET={target}")

    assert code != 0
    assert "Only for home" in output
    assert calls == ""


def test_the_versions_never_replace_a_targets_settings() -> None:
    names = r"(?m)^([A-Z_]+)="
    versions = (KUBE / "infra/platform/versions.env").read_text()
    settings = (EXAMPLE / "target.env").read_text()

    assert not set(re.findall(names, versions)) & set(re.findall(names, settings))


@pytest.mark.parametrize(
    ("certificates", "issuer"), [("test", "letsencrypt-test"), ("real", "letsencrypt")]
)
def test_real_certificates_replace_test_ones(
    target: Path, certificates: str, issuer: str
) -> None:
    """Only a new name makes cert-manager ask for each of them again."""
    settings = target / "target.env"
    text = re.sub(
        "CERTIFICATES=.*", f"CERTIFICATES={certificates}", settings.read_text()
    )
    settings.write_text(text)

    done = subprocess.run(
        [PROJECTS / "pi_roam/scripts/render.sh"],
        env={**os.environ, "TARGET": str(target)},
        capture_output=True,
        text=True,
        check=True,
    )

    found = re.findall(r"cluster-issuer: (.*)", done.stdout)
    assert len(found) == 6
    assert set(found) == {issuer}


def test_shared_files_name_no_cluster_or_provider() -> None:
    """Or the next cluster needs a copy of them."""
    names = re.compile(
        r"scaleway|azure|(?<!ghcr\.io/)jwnwilson|desktop-worker|raspberrypi|rasp-worker",
        re.IGNORECASE,
    )
    listed = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "--", *SHARED],
        cwd=PROJECTS,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    files = [PROJECTS / one for one in listed if one not in HOMES_OWN]
    found = [
        f"{file.relative_to(PROJECTS)}: {line.strip()}"
        for file in files
        if file.is_file() and file.suffix not in (".png", ".lock", ".js")
        for line in file.read_text().splitlines()
        if names.search(line)
    ]

    assert len(files) > 50
    assert found == []
