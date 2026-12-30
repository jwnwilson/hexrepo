"""Pull request jobs run unreviewed code, so they must never receive secrets."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOWS_DIR = Path(__file__).resolve().parents[3] / ".github" / "workflows"
WORKFLOW_PATHS = sorted([*WORKFLOWS_DIR.glob("*.yml"), *WORKFLOWS_DIR.glob("*.yaml")])
APPROVED_ENVIRONMENT = "production"
MAIN_ONLY = "github.ref == 'refs/heads/main'"
# Skips quoted strings, which can contain braces. Context names ignore case.
SECRET_EXPRESSION = re.compile(r"\$\{\{(?:'[^']*'|[^'}])*?\bsecrets\b", re.IGNORECASE)


def uses_secrets(node: Any) -> bool:
    if isinstance(node, dict):
        return any(uses_secrets(value) for value in node.values())
    if isinstance(node, list):
        return any(uses_secrets(item) for item in node)
    return bool(SECRET_EXPRESSION.search(str(node)))


def job_uses_secrets(job: dict[str, Any]) -> bool:
    # A job-level `secrets` key hands secrets to a reusable workflow
    return "secrets" in job or uses_secrets(job)


def environment_name(job: dict[str, Any]) -> str | None:
    environment = job.get("environment")
    return environment.get("name") if isinstance(environment, dict) else environment


def test_finds_workflows() -> None:
    assert WORKFLOW_PATHS


@pytest.mark.parametrize("workflow_path", WORKFLOW_PATHS, ids=lambda path: path.name)
def test_secrets_only_reach_jobs_in_production(workflow_path: Path) -> None:
    workflow = yaml.safe_load(workflow_path.read_text())

    exposed_jobs = [
        name
        for name, job in workflow["jobs"].items()
        if job_uses_secrets(job) and environment_name(job) != APPROVED_ENVIRONMENT
    ]

    assert not uses_secrets(workflow.get("env", {})), "secrets in workflow-level env"
    assert exposed_jobs == []


@pytest.mark.parametrize("workflow_path", WORKFLOW_PATHS, ids=lambda path: path.name)
def test_pull_requests_never_wait_for_production_approval(workflow_path: Path) -> None:
    workflow = yaml.safe_load(workflow_path.read_text())
    # YAML reads the key `on` as true
    if "pull_request" not in workflow[True]:
        return

    waiting_jobs = [
        name
        for name, job in workflow["jobs"].items()
        if environment_name(job) and MAIN_ONLY not in job.get("if", "")
    ]

    assert waiting_jobs == []


@pytest.mark.parametrize(
    "job",
    [
        {"env": {"KEY": "${{ secrets.KEY }}"}},
        {"env": {"KEY": "${{ secrets['KEY'] }}"}},
        {"env": {"ALL": "${{ toJSON(secrets) }}"}},
        {"env": {"KEY": "${{ format('{0}', secrets.KEY) }}"}},
        {"env": {"KEY": "${{ SECRETS.KEY }}"}},
        {"env": {"KEY": "${{\nsecrets.KEY }}"}},
        {"uses": "./.github/workflows/other.yaml", "secrets": "inherit"},
    ],
)
def test_detects_each_way_a_job_can_receive_secrets(job: dict[str, Any]) -> None:
    assert job_uses_secrets(job)


def test_ignores_jobs_without_secrets() -> None:
    assert not job_uses_secrets({"steps": [{"run": "make check-secrets.txt"}]})


def test_ignores_the_word_secrets_outside_an_expression() -> None:
    assert not job_uses_secrets({"name": "${{ matrix.app }} secrets"})
