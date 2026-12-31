"""The apps' deploys must also work on a new, empty cluster."""

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
PROJECTS = REPO / "projects"
RASPBERRY = PROJECTS / "raspberry_kube"
CREATED_BY_THE_LOGIN_JOB = "ecr-credentials"

# Records what changes, and knows only what $HAS lists
KUBECTL = """#!/bin/bash
case "$*" in
  *"get configmap"*platform*) [[ $HAS == *platform* ]] && echo configmap/platform ;;
  *"get secret ecr-credentials"*) [[ $HAS == *ecr* ]] && echo secret/ecr-credentials ;;
  *"get secret"*) echo 1 ;;
  "apply "*) echo "apply $(cat 2> /dev/null | grep -m 1 '^kind:') $*" >> "$LOG" ;;
  *) echo "$*" >> "$LOG" ;;
esac
exit 0
"""


def run(folder: Path, script: Path, *arguments: str, **env: str) -> tuple[int, str]:
    """Runs the real script, with a kubectl that reaches no cluster."""
    commands = {
        "kubectl": KUBECTL,
        "gh": "#!/bin/bash\necho $GITHUB_HAS | tr ' ' '\\n'",
    }
    for name, body in commands.items():
        (folder / name).write_text(body)
        (folder / name).chmod(0o755)
    log = folder / "log"
    log.touch()
    result = subprocess.run(
        [script, *arguments],
        env=os.environ
        | {"HAS": "", "GITHUB_HAS": "", "LOG": str(log), "TMPDIR": str(folder)}
        | env
        | {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result.returncode, log.read_text() + result.stdout + result.stderr


@pytest.mark.parametrize(("has", "runs"), [("", True), ("ecr", False)])
def test_private_images_can_be_downloaded_at_once(
    tmp_path: Path, has: str, runs: bool
) -> None:
    """The job that signs in to the image store only runs every six hours."""
    code, log = run(
        tmp_path,
        PROJECTS / "llm_training_service/scripts/deploy.sh",
        "registry",
        "1",
        HAS=has,
    )

    assert code == 0
    assert ("create job" in log) is runs
    if runs:
        assert log.index("create job") < log.index("kind: Deployment")


@pytest.mark.parametrize("name", ["aipet", "llm_training_service"])
def test_deploys_dont_need_the_app_to_be_running(name: str) -> None:
    job = load(name)["jobs"]["deploy"]
    login = next(s for s in job["steps"] if s.get("name") == "Log in to the cluster")

    assert "get deployment" not in login["run"]


@pytest.mark.parametrize("name", ["aipet", "llm_training_service"])
def test_deploys_create_every_secret_the_app_reads(name: str) -> None:
    folder = PROJECTS / name / "infra/k3s/app"
    manifests = [
        path.read_text()
        for path in folder.rglob("*.yaml")
        if not path.name.endswith((".example.yaml", ".secret.yaml"))
    ]
    needed = set(
        re.findall(r"secretKeyRef:\s+name: (\S+)", "\n".join(manifests)),
    )
    steps = [str(step.get("run")) for step in load(name)["jobs"]["deploy"]["steps"]]
    created = set(re.findall(r"to-cluster (\S+)", "\n".join(steps)))

    assert needed - created - {CREATED_BY_THE_LOGIN_JOB} == set()


def test_apps_need_the_new_platform(tmp_path: Path) -> None:
    """Without it, this is the cluster in use, or one that isn't ready."""
    login = tmp_path / "login.yaml"
    login.write_text("login")

    code, log = run(
        tmp_path, RASPBERRY / "scripts/deploy-apps.sh", CLUSTER_LOGIN=str(login)
    )

    assert code != 0
    assert "platform-apply" in log
    assert "apply " not in log.replace("platform-apply", "")


def test_names_each_missing_secret(tmp_path: Path) -> None:
    code, log = run(
        tmp_path,
        RASPBERRY / "scripts/check-secrets.sh",
        GITHUB_HAS="AIPET_AUTH0_DOMAIN",
    )

    assert code != 0
    assert "LLM_DATABASE_URL" in log
    assert "AIPET_AUTH0_DOMAIN" not in log


def load(name: str) -> dict[str, Any]:
    workflow: dict[str, Any] = yaml.safe_load(
        (REPO / f".github/workflows/{name}.yaml").read_text()
    )
    return workflow
