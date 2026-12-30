"""Copies an app's secrets between the cluster and GitHub. Mistakes here would
print secrets, or replace a running app's secrets with blanks."""

import base64
import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "raspberry_kube/scripts/app-secret.sh"
KUBECTL = """#!/bin/bash
echo "$*" >> "$CALLS"
case "$1" in
  get) echo "$SECRET_JSON" ;;
  create)
    for argument in "$@"; do
      [[ $argument == --from-file=* ]] || continue
      pair="${argument#--from-file=}"
      echo "${pair%%=*}: $(cat "${pair#*=}")"
    done ;;
  apply) cat > "$APPLIED" ;;
esac
"""
GH = """#!/bin/bash
echo "$* <- $(cat)" >> "$CALLS"
"""


@pytest.fixture
def commands(tmp_path: Path) -> Path:
    for name, body in {"kubectl": KUBECTL, "gh": GH}.items():
        (tmp_path / name).write_text(body)
        (tmp_path / name).chmod(0o755)
    (tmp_path / "calls").touch()
    return tmp_path


def run(
    commands: Path, *arguments: str, **env: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [SCRIPT, *arguments],
        env={
            "PATH": f"{commands}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(commands / "calls"),
            "APPLIED": str(commands / "applied"),
            **env,
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_copies_to_github_without_showing_values(commands: Path) -> None:
    values = {"auth0-domain": "hidden-1", "aipet-llm-url": "hidden 2\nline"}
    encoded = {k: base64.b64encode(v.encode()).decode() for k, v in values.items()}

    result = run(
        commands,
        "to-github",
        "aipet-server-secrets",
        "AIPET",
        SECRET_JSON=json.dumps({"data": encoded}),
    )

    calls = (commands / "calls").read_text()
    assert result.returncode == 0, result.stderr
    assert "secret set AIPET_AUTH0_DOMAIN --env production" in calls
    assert "<- hidden-1" in calls
    # The prefix isn't repeated when the key already has it
    assert "secret set AIPET_LLM_URL --env production" in calls
    assert "<- hidden 2\nline" in calls
    assert "hidden" not in result.stdout + result.stderr


def test_refuses_to_copy_a_blank_value_to_github(commands: Path) -> None:
    secret = json.dumps({"data": {"auth0-domain": ""}})

    result = run(commands, "to-github", "app", "AIPET", SECRET_JSON=secret)

    assert result.returncode != 0
    assert "secret set" not in (commands / "calls").read_text()


def test_applies_values_to_the_cluster(commands: Path) -> None:
    result = run(
        commands,
        *("to-cluster", "app", "AIPET", "auth0-domain", "aipet-llm-url"),
        AIPET_AUTH0_DOMAIN="hidden $1",
        AIPET_LLM_URL="http://llm",
    )

    assert result.returncode == 0, result.stderr
    assert (commands / "applied").read_text() == (
        "auth0-domain: hidden $1\naipet-llm-url: http://llm\n"
    )
    # Arguments are visible to every process on the computer
    assert "hidden" not in (commands / "calls").read_text() + result.stdout


@pytest.mark.parametrize("env", [{}, {"AIPET_AUTH0_DOMAIN": ""}])
def test_a_missing_value_leaves_the_cluster_alone(
    commands: Path, env: dict[str, str]
) -> None:
    result = run(
        commands,
        *("to-cluster", "app", "AIPET", "auth0-domain", "aipet-llm-url"),
        AIPET_LLM_URL="http://llm",
        **env,
    )

    assert result.returncode != 0
    assert "AIPET_AUTH0_DOMAIN" in result.stderr
    assert (commands / "calls").read_text() == ""
