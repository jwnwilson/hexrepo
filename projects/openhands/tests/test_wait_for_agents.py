"""A deploy restarts the agents, so it waits until none is working."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts/wait-for-agents.sh"
# Gives the next answer each time, and repeats the last. "broken" fails.
KUBECTL = """
case "$1" in
  get) [[ -z "$POD_FAILS" ]] || exit 1; echo "$POD"; exit ;;
esac
count=$(cat "$FOLDER/count" 2> /dev/null || echo 0)
answers=($ANSWERS)
[[ $count -lt ${#answers[@]} ]] || count=$((${#answers[@]} - 1))
echo $((count + 1)) > "$FOLDER/count"
[[ ${answers[$count]} != broken ]] || exit 1
echo "${answers[$count]}"
"""


def wait(
    folder: Path, namespace: str = "openhands", **env: str
) -> tuple[int, str, int]:
    stand_ins = {"kubectl": KUBECTL, "sleep": 'echo "$1" >> "$FOLDER/slept"'}
    for name, script in stand_ins.items():
        (folder / name).write_text(f"#!/bin/bash\n{script}\n")
        (folder / name).chmod(0o755)
    result = subprocess.run(
        [SCRIPT, namespace],
        env=os.environ
        | {"POD": "2026-12-30T00:00:00Z", "POD_FAILS": "", "ANSWERS": "0"}
        | env
        | {"FOLDER": str(folder), "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    slept = folder / "slept"
    waits = len(slept.read_text().splitlines()) if slept.exists() else 0
    return result.returncode, result.stdout + result.stderr, waits


@pytest.mark.parametrize("namespace", ["openhands", "pi-roam"])
@pytest.mark.parametrize(
    ("env", "waits"),
    [
        ({}, 0),
        ({"ANSWERS": "2 1 0"}, 2),
        # Not knowing is not the same as nobody working
        ({"ANSWERS": "broken nonsense 0"}, 2),
        # A broken app has no agents, and a deploy may be the way to fix it
        ({"POD": "", "ANSWERS": "broken"}, 0),
    ],
    ids=["idle", "working", "unclear", "not running"],
)
def test_waits_only_while_an_agent_works(
    tmp_path: Path, namespace: str, env: dict[str, str], waits: int
) -> None:
    code, output, waited = wait(tmp_path, namespace, **env)

    assert code == 0, output
    assert waited == waits


@pytest.mark.parametrize(
    "env", [{"ANSWERS": "1"}, {"ANSWERS": "broken"}, {"POD_FAILS": "1"}]
)
def test_gives_up_instead_of_interrupting(tmp_path: Path, env: dict[str, str]) -> None:
    code, output, waited = wait(tmp_path, **env)

    assert code == 1
    assert "Nothing was deployed" in output
    assert waited * 30 == 3600


def test_refuses_an_app_it_does_not_know(tmp_path: Path) -> None:
    assert wait(tmp_path, "default")[0] == 1
