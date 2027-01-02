"""GitHub only waits for working agents if the deploy restarts them."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT = Path(__file__).parents[1]
# Renders for real. Answers with what runs, or with what would run
KUBECTL = """
case "$*" in
  kustomize*) [[ -z "$RENDER_FAILS" ]] || exit 1; exec REAL_KUBECTL "$@" ;;
  *"--dry-run=server"*)
    [[ "$*" == *"-l app=canvas"* ]] || exit 9
    cat > /dev/null; [[ -z "$DRY_RUN_FAILS" ]] || exit 1; printf %s "$NEW" ;;
  "get statefulset canvas"*".spec.template}"*) [[ -z "$GET_FAILS" ]] || exit 1; printf %s "$NOW" ;;
  "get statefulset canvas"*Revision*) printf %s "$REVISIONS" ;;
  *) echo "unexpected: $*" >&2; exit 9 ;;
esac
"""
SAME = {"NOW": '{"a":1}', "NEW": '{"a":1}', "REVISIONS": "canvas-1 canvas-1"}


def will_restart(folder: Path, **env: str) -> str:
    real = shutil.which("kubectl")
    assert real, "kubectl is needed to render the manifests"
    path = folder / "kubectl"
    path.write_text(f"#!/bin/bash\n{KUBECTL.replace('REAL_KUBECTL', real)}")
    path.chmod(0o755)
    problems = dict.fromkeys(("RENDER_FAILS", "DRY_RUN_FAILS", "GET_FAILS"), "")
    result = subprocess.run(
        [PROJECT / "scripts/will-restart.sh"],
        env=os.environ
        | problems
        | SAME
        | env
        | {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result.stdout.strip()


def test_an_unchanged_pod_stays(tmp_path: Path) -> None:
    assert will_restart(tmp_path) == "no"


@pytest.mark.parametrize(
    "env",
    [
        {"NEW": '{"a":2}'},
        {"NOW": "", "NEW": ""},
        {"REVISIONS": "canvas-1 canvas-2"},
        {"REVISIONS": ""},
        {"RENDER_FAILS": "1"},
        {"DRY_RUN_FAILS": "1"},
        {"GET_FAILS": "1"},
    ],
    ids=[
        "changed",
        "no answer",
        "an earlier deploy did not finish",
        "no revisions",
        "cannot render",
        "refused",
        "offline",
    ],
)
def test_anything_else_counts_as_a_restart(tmp_path: Path, env: dict[str, str]) -> None:
    """Or a deploy could interrupt an agent."""
    assert will_restart(tmp_path, **env) != "no"
