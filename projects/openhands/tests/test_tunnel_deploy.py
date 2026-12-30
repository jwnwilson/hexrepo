"""The tunnel can send visitors to either ingress controller, but never by accident."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

PROJECTS = Path(__file__).parents[2]
SCRIPT = "raspberry_kube/scripts/deploy-frp.sh"
AT_HOME, THROUGH_THE_TUNNEL = "https://127.0.0.1", "https://1.1.1.1"
KUBECTL = """
case "$*" in
  *"{.data.controller}"*) echo "$CONTROLLER" ;;
  *"{.status.readyReplicas}"*) echo "$TRAEFIK_READY" ;;
  "config view "*) echo "$SERVER" ;;
  "create configmap frp-server "*) echo "$*" >> "$LOG" ;;
  "apply "*) cat > /dev/null ;;
esac
"""


def deploy(folder: Path, **env: str) -> tuple[int, str]:
    """Runs the real script, with nothing that could reach the server or cluster."""
    shutil.copytree(PROJECTS / "raspberry_kube/scripts", folder / "scripts")
    shutil.copytree(PROJECTS / "raspberry_kube/infra/frp", folder / "infra/frp")
    (folder / "bin").mkdir()
    for name, script in {"kubectl": KUBECTL, "ssh": "echo credential"}.items():
        (folder / "bin" / name).write_text(f"#!/bin/bash\n{script}")
        (folder / "bin" / name).chmod(0o755)
    log = folder / "log"
    log.touch()
    result = subprocess.run(
        [folder / "scripts/deploy-frp.sh", "192.0.2.1"],
        env=os.environ
        | {"CONTROLLER": "", "TRAEFIK_READY": "2", "SERVER": AT_HOME, "LOG": str(log)}
        | env
        | {"PATH": f"{folder}/bin{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result.returncode, log.read_text()


@pytest.mark.parametrize(
    ("env", "service"),
    [
        ({}, "ingress-nginx-controller.default"),
        ({"INGRESS": "traefik"}, "traefik.traefik"),
        # A later deploy, for new credentials, must not move visitors back
        ({"CONTROLLER": "traefik", "SERVER": THROUGH_THE_TUNNEL}, "traefik.traefik"),
        (
            {"CONTROLLER": "traefik", "INGRESS": "ingress-nginx"},
            "ingress-nginx-controller.default",
        ),
    ],
    ids=["first time", "switch", "deploy again", "go back"],
)
def test_visitors_go_to_the_chosen_controller(
    tmp_path: Path, env: dict[str, str], service: str
) -> None:
    code, settings = deploy(tmp_path, **env)

    assert code == 0
    assert f"=ingress={service}.svc.cluster.local" in settings


@pytest.mark.parametrize(
    "env",
    [
        {"INGRESS": "traefik", "TRAEFIK_READY": ""},
        {"INGRESS": "traefik", "SERVER": THROUGH_THE_TUNNEL},
        {"INGRESS": "ngrok"},
    ],
    ids=["traefik not running", "no way back if it fails", "unknown"],
)
def test_nothing_changes_when_a_switch_is_unsafe(
    tmp_path: Path, env: dict[str, str]
) -> None:
    code, settings = deploy(tmp_path, **env)

    assert code != 0
    assert settings == ""


@pytest.mark.parametrize(
    "folder",
    ["openhands/infra/k3s/app", "pi_roam/infra/app", "raspberry_kube/infra/frp/app"],
)
def test_policies_name_both_controllers(folder: str) -> None:
    """A policy that forgets one breaks its app as soon as the tunnel switches."""
    policies = [
        manifest
        for path in (PROJECTS / folder).glob("*.yaml")
        for manifest in yaml.safe_load_all(path.read_text())
        if manifest and manifest.get("kind") == "NetworkPolicy"
    ]
    named = [
        {
            peer["podSelector"]["matchLabels"]["app.kubernetes.io/name"]: peer[
                "namespaceSelector"
            ]["matchLabels"]["kubernetes.io/metadata.name"]
            for rules, peers in (("ingress", "from"), ("egress", "to"))
            for rule in policy["spec"].get(rules, [])
            for peer in rule[peers]
            if "app.kubernetes.io/name" in str(peer)
        }
        for policy in policies
    ]

    assert any(named)
    for controllers in filter(None, named):
        assert controllers == {"ingress-nginx": "default", "traefik": "traefik"}
