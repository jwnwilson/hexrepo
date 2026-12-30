"""Every command that changes DNS must point it at the cluster's tunnel."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECTS = Path(__file__).resolve().parents[2]
ADDRESS = "192.0.2.1"
KUBECTL = """case "$*" in
  *deployment*) echo "$READY" ;;
  *configmap*) echo "$ADDRESS" ;;
esac"""


def write(path: Path, script: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/bash\n{script}\n")
    path.chmod(0o755)


def plan(folder: Path, project: str, target: str, **env: str) -> tuple[int, str]:
    """Runs the real target, with nothing that could reach AWS or the cluster."""
    for name in ("openhands", "pi_roam", "raspberry_kube"):
        (folder / name).mkdir()
        shutil.copy(PROJECTS / name / "Makefile", folder / name)
        write(folder / name / "scripts/setting.sh", "echo app.example.com")
    script = "raspberry_kube/scripts/tunnel-address.sh"
    shutil.copy(PROJECTS / script, folder / script)
    write(folder / "bin/kubectl", KUBECTL)
    write(folder / "bin/aws", "true")
    write(
        folder / "bin/terraform",
        '[[ "$*" != *" plan" ]] || echo "address=$TF_VAR_ingress_ip"',
    )
    result = subprocess.run(
        ["make", target],
        cwd=folder / project,
        env=os.environ
        | {"ADDRESS": ADDRESS, "READY": "1"}
        | env
        | {"PATH": f"{folder}/bin{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout


@pytest.mark.parametrize(
    ("project", "target"),
    [("openhands", "k3s-plan"), ("pi_roam", "plan"), ("raspberry_kube", "dns-plan")],
)
def test_dns_points_at_the_tunnel(tmp_path: Path, project: str, target: str) -> None:
    code, output = plan(tmp_path, project, target)

    assert code == 0
    assert f"address={ADDRESS}" in output


@pytest.mark.parametrize(
    "env",
    [{"ADDRESS": ""}, {"READY": ""}],
    ids=["no address", "not connected"],
)
def test_dns_stays_put_when_the_tunnel_is_not_there(
    tmp_path: Path, env: dict[str, str]
) -> None:
    code, output = plan(tmp_path, "raspberry_kube", "dns-plan", **env)

    assert code != 0
    assert "address=" not in output
