"""The tunnel's commands find the server Terraform made, unless told another."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2] / "raspberry_kube"
# Like the real one, succeeds even when there is no server
TERRAFORM = """[[ "$*" != *" output "* ]] || printf '%s' "$MADE" """


def write(path: Path, script: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/bash\n{script}\n")
    path.chmod(0o755)


def run(folder: Path, *command: str, made: str) -> tuple[int, str]:
    """Runs the real target, with nothing that could reach a server or AWS."""
    shutil.copy(PROJECT / "Makefile", folder)
    (folder / "scripts").mkdir()
    shutil.copy(PROJECT / "scripts/edge-address.sh", folder / "scripts")
    write(folder / "scripts/deploy-frp.sh", 'echo "used $1"')
    write(folder / "bin/ssh", 'echo "used ${1#root@}"')
    write(folder / "bin/scp", "true")
    write(folder / "bin/aws", "true")
    write(folder / "bin/terraform", TERRAFORM)
    result = subprocess.run(
        ["make", *command],
        cwd=folder,
        env=os.environ
        | {"MADE": made, "PATH": f"{folder}/bin{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout


@pytest.mark.parametrize("target", ["tunnel-server", "tunnel-deploy"])
@pytest.mark.parametrize(
    ("given", "used"),
    [([], "192.0.2.1"), (["IP=192.0.2.2"], "192.0.2.2")],
    ids=["from Terraform", "given"],
)
def test_uses_the_right_server(
    tmp_path: Path, target: str, given: list[str], used: str
) -> None:
    code, output = run(tmp_path, target, *given, made="192.0.2.1")

    assert code == 0
    assert f"used {used}\n" in output


@pytest.mark.parametrize("target", ["tunnel-server", "tunnel-deploy"])
@pytest.mark.parametrize(
    "made", ["", "Warning: No outputs found"], ids=["nothing", "a warning"]
)
def test_stops_when_there_is_no_server(tmp_path: Path, target: str, made: str) -> None:
    code, output = run(tmp_path, target, made=made)

    assert code != 0
    assert "used" not in output
