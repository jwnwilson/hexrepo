"""A failed run on main calls a webhook in Pi Roam, where an agent looks into it."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github/workflows"
ALERT = yaml.safe_load((WORKFLOWS / "deploy_alerts.yaml").read_text())
JOB = ALERT["jobs"]["alert"]
TIME_LIMIT = "The job has exceeded the maximum execution time of 2h0m0s"
TOO_SLOW = 2
STEPS_ASIDE = "Stop if main has a newer version"
RUN = {
    "RUN_ID": "7",
    "RUN_ATTEMPT": "2",
    "WORKFLOW": "Pi Roam",
    "COMMIT": "abc",
    "CONCLUSION": "failure",
    "RUN_URL": "https://github.com/o/r/actions/runs/7",
    "GITHUB_REPOSITORY": "o/r",
}


def failed(job: str, *steps: str) -> dict[str, Any]:
    done = {"name": "Set up job", "conclusion": "success"}
    failures = [{"name": step, "conclusion": "failure"} for step in steps]
    return {"id": 1, "name": job, "conclusion": "failure", "steps": [done, *failures]}


def cancelled(number: int) -> dict[str, Any]:
    step = {"name": "Deploy", "conclusion": "cancelled"}
    return {"id": number, "name": "deploy", "conclusion": "cancelled", "steps": [step]}


class Runner:
    """Runs the workflow's real script, with stand-ins for GitHub and the network."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.stand_in(
            "gh",
            'case "$2" in\n'
            f'  */check-runs/{TOO_SLOW}/*) echo \'[{{"message": "{TIME_LIMIT}"}}]\';;\n'
            '  */check-runs/*) echo \'[{"message": "The run was canceled by @x."}]\';;\n'
            '  *) cat "$FOLDER/jobs.json";;\n'
            "esac",
        )
        self.stand_in(
            "curl",
            'echo "$*" > "$FOLDER/args"\n'
            'while [ $# -gt 0 ]; do case "$1" in\n'
            '  --data-binary) printf %s "$2" > "$FOLDER/body"; shift;;\n'
            '  -H) case "$2" in @*) cat "${2#@}" > "$FOLDER/login";; esac; shift;;\n'
            "esac; shift; done\n"
            'echo "$ANSWER"',
        )

    def stand_in(self, name: str, script: str) -> None:
        path = self.folder / name
        path.write_text(f"#!/bin/bash\n{script}\n")
        path.chmod(0o755)

    def run(self, *jobs: dict[str, Any], **env: str) -> int:
        (self.folder / "jobs.json").write_text(json.dumps({"jobs": jobs}))
        (step,) = JOB["steps"]
        settings = {
            "ALERTS_URL": "https://roam.test/hook",
            "ALERTS_SECRET": "made-up",
            "ANSWER": '{"accepted": true}',
        }
        path = {
            "PATH": f"{self.folder}:{os.environ['PATH']}",
            "FOLDER": str(self.folder),
        }
        return subprocess.run(
            ["bash", "-e", "-o", "pipefail", "-c", step["run"]],
            env={**os.environ, **RUN, **settings, **path, **env},
            check=False,
        ).returncode

    def read(self, name: str) -> str | None:
        path = self.folder / name
        return path.read_text() if path.exists() else None


@pytest.fixture
def runner(tmp_path: Path) -> Runner:
    return Runner(tmp_path)


def test_says_what_failed_without_showing_the_secret(runner: Runner) -> None:
    passed = {"name": "test", "conclusion": "success", "steps": []}

    assert runner.run(passed, failed("deploy", "Deploy")) == 0

    assert json.loads(runner.read("body") or "") == {
        "type": "deploy_failed",
        "workflow": "Pi Roam",
        "commit": "abc",
        "run": "7",
        "attempt": "2",
        "url": RUN["RUN_URL"],
        "failed": [{"job": "deploy", "steps": ["Deploy"]}],
    }
    args = runner.read("args") or ""
    assert "Idempotency-Key: 7-2" in args
    assert "made-up" not in args
    assert runner.read("login") == "Authorization: Bearer made-up\n"


@pytest.mark.parametrize(
    ("jobs", "is_sent"),
    [
        ([failed("deploy", STEPS_ASIDE)], False),
        ([failed("deploy", STEPS_ASIDE), failed("test", "Test")], True),
        # GitHub's own machine can stop before any step fails
        ([failed("deploy")], True),
    ],
)
def test_a_deploy_that_made_way_for_a_newer_one_is_no_failure(
    runner: Runner, jobs: list[dict[str, Any]], is_sent: bool
) -> None:
    assert runner.run(*jobs) == 0
    assert (runner.read("body") is not None) is is_sent


@pytest.mark.parametrize(("job", "is_sent"), [(TOO_SLOW, True), (3, False)])
def test_a_deploy_that_took_too_long_is_told_from_a_cancelled_one(
    runner: Runner, job: int, is_sent: bool
) -> None:
    """GitHub calls both cancelled."""
    assert runner.run(cancelled(job), CONCLUSION="cancelled") == 0
    assert (runner.read("body") is not None) is is_sent


def test_a_workflow_that_could_not_start_is_sent(runner: Runner) -> None:
    assert runner.run(CONCLUSION="startup_failure") == 0
    assert runner.read("body") is not None


@pytest.mark.parametrize(
    ("answer", "is_fine"),
    [
        ('{"accepted": false, "duplicate": true}', True),
        # The name isn't in the automation's list, so no agent starts
        ('{"accepted": false, "filtered": true}', False),
        ("<html>Found</html>", False),
    ],
)
def test_an_alert_that_starts_no_agent_fails_the_run(
    runner: Runner, answer: str, is_fine: bool
) -> None:
    assert (runner.run(failed("deploy", "Deploy"), ANSWER=answer) == 0) is is_fine


def test_does_nothing_until_it_is_set_up(runner: Runner) -> None:
    assert runner.run(failed("deploy", "Deploy"), ALERTS_URL="") == 0
    assert runner.read("body") is None


@pytest.mark.parametrize("broken", ["gh", "curl"])
def test_an_alert_that_was_not_sent_fails_the_run(runner: Runner, broken: str) -> None:
    runner.stand_in(broken, "exit 22")

    assert runner.run(failed("deploy", "Deploy")) != 0


def test_every_workflow_that_deploys_is_watched() -> None:
    workflows = [yaml.safe_load(path.read_text()) for path in WORKFLOWS.glob("*.yaml")]
    deploying = {
        workflow["name"]
        for workflow in workflows
        if workflow["name"] != ALERT["name"]
        and any(job.get("environment") for job in workflow["jobs"].values())
    }
    # YAML reads the key `on` as true
    watched = ALERT[True]["workflow_run"]

    assert set(watched["workflows"]) == deploying
    assert watched["types"] == ["completed"]


def test_a_pull_request_cannot_start_an_agent() -> None:
    """A fork's branch can be called main too."""
    assert "workflow_run.event != 'pull_request'" in JOB["if"]
    # Names from outside could run as code if they were pasted into the script
    assert "${{" not in JOB["steps"][0]["run"]


def test_the_step_it_ignores_still_has_that_name() -> None:
    for name in ("openhands", "pi_roam"):
        workflow = yaml.safe_load((WORKFLOWS / f"{name}.yaml").read_text())
        steps = workflow["jobs"]["deploy"]["steps"]
        assert STEPS_ASIDE in [step.get("name") for step in steps]
