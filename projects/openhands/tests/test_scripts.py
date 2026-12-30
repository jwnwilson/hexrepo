"""Runs the real scripts in a copy of the project, with stand-ins for the
commands that would reach another computer."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

PROJECT = Path(__file__).parents[1]
ADMIN = {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}
AGENT = {"actor_id": 12, "actor_type": "Integration", "bypass_mode": "always"}
WRITERS = {**ADMIN, "actor_id": 4}
STRICT = {
    "required_approving_review_count": 1,
    "dismiss_stale_reviews_on_push": True,
    "require_last_push_approval": True,
}

# Answers like GitHub, and adds rules that are posted to it
GH = r"""
here=$(dirname "$0")
filter=.
for ((i = 1; i <= $#; i++)); do
  if [[ "${!i}" == --jq ]]; then next=$((i + 1)); filter=${!next}; fi
done
case "$*" in
  *"-X POST"*)
    [[ "$*" == *repos/some-org/hexrepo/rulesets* ]] || exit 1
    jq '. + {id: 2}' > "$here/2.json" ;;
  *repos/some-org/hexrepo/rules/branches/main*)
    jq -s '[.[] | .id as $id | .rules[] | . + {ruleset_id: $id}]' "$here"/[0-9].json | jq -r "$filter" ;;
  *repos/some-org/hexrepo/rulesets/*)
    [[ "$*" =~ rulesets/([0-9]+) ]] && jq -r "$filter" "$here/${BASH_REMATCH[1]}.json" ;;
  *repos/some-org/hexrepo*) echo main ;;
  *) exit 1 ;;
esac
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    shutil.copytree(PROJECT / "scripts", tmp_path / "scripts")
    (tmp_path / "infra/tf").mkdir(parents=True)
    (tmp_path / "infra/tf/terraform.tfvars").touch()
    (tmp_path / "src").mkdir()
    (tmp_path / "bin").mkdir()
    return tmp_path


def stand_in(project: Path, name: str, body: str) -> None:
    path = project / "bin" / name
    path.write_text(f"#!/bin/bash\n{body}\n")
    path.chmod(0o755)


def run(
    project: Path, script: str, *args: str, **env: str
) -> subprocess.CompletedProcess[str]:
    path = f"{project / 'bin'}{os.pathsep}{os.environ['PATH']}"
    return subprocess.run(
        [project / "scripts" / script, *args],
        env={**os.environ, "PATH": path, **env},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def protect(
    project: Path, bypass: object, parameters: object, ruleset_id: int = 1
) -> tuple[str, bool]:
    ruleset = {
        "id": ruleset_id,
        "bypass_actors": bypass,
        "rules": [{"type": "pull_request", "parameters": parameters}],
    }
    (project / "bin/1.json").write_text(json.dumps(ruleset))
    stand_in(project, "gh", GH)
    stand_in(
        project,
        "uv",
        'case "$*" in *installation*) echo some-org 12 ;; *) echo hexrepo ;; esac',
    )
    result = run(project, "protect-main.sh")
    assert result.returncode == 0, result.stderr
    return result.stdout, (project / "bin/2.json").exists()


def test_accepts_a_rule_the_agent_cannot_get_around(project: Path) -> None:
    output, added = protect(project, [ADMIN], STRICT)

    assert output.startswith("ok")
    assert not added


@pytest.mark.parametrize(
    ("bypass", "parameters"),
    [
        ([ADMIN, AGENT], STRICT),
        ([WRITERS], STRICT),
        (None, STRICT),
        ([ADMIN], {**STRICT, "require_last_push_approval": False}),
        ([ADMIN], {**STRICT, "required_approving_review_count": 0}),
    ],
    ids=["app-exempt", "writers-exempt", "exemptions-hidden", "own-push", "no-review"],
)
def test_adds_a_rule_when_the_agent_could_get_around_it(
    bypass: object, parameters: object, project: Path
) -> None:
    output, added = protect(project, bypass, parameters)

    assert output.startswith("added")
    assert added


def test_setup_keeps_a_last_line_without_a_newline(project: Path) -> None:
    (project / ".env.host").write_text(
        "LOCAL_BACKEND_API_KEY=\nGITHUB_REPOSITORIES=hexrepo"
    )
    stand_in(project, "aws", "exit 0")
    stand_in(project, "gh", "exit 0")

    run(project, "setup.sh")

    assert "\nGITHUB_REPOSITORIES=hexrepo" in (project / ".env.host").read_text()


def test_saving_a_secret_keeps_a_last_line_without_a_newline(project: Path) -> None:
    (project / ".env.host").write_text("HCLOUD_TOKEN=\nGITHUB_REPOSITORIES=hexrepo")
    stand_in(project, "pbpaste", f"printf {'x' * 40}")
    stand_in(project, "pbcopy", "exit 0")

    result = run(project, "save-setting.sh", "HCLOUD_TOKEN")

    assert result.returncode == 0, result.stderr
    assert (project / ".env.host").read_text() == (
        f"HCLOUD_TOKEN={'x' * 40}\nGITHUB_REPOSITORIES=hexrepo\n"
    )


def test_can_save_a_setting_added_since_the_file_was_made(project: Path) -> None:
    (project / ".env.host").write_text("GITHUB_REPOSITORIES=hexrepo")
    (project / ".env.host.example").write_text("NOTION_TOKEN=\n")
    stand_in(project, "pbpaste", f"printf {'x' * 40}")
    stand_in(project, "pbcopy", "exit 0")

    result = run(project, "save-setting.sh", "NOTION_TOKEN")

    assert result.returncode == 0, result.stderr
    assert (project / ".env.host").read_text() == (
        f"GITHUB_REPOSITORIES=hexrepo\nNOTION_TOKEN={'x' * 40}\n"
    )
    assert run(project, "save-setting.sh", "NOTION_TOKN").returncode == 1


def test_can_save_a_setting_for_another_project(project: Path) -> None:
    (project / ".env.host").write_text("HCLOUD_TOKEN=\n")
    (project / ".env.roam").write_text("ANTHROPIC_API_KEY=\n")
    stand_in(project, "pbpaste", f"printf {'x' * 40}")
    stand_in(project, "pbcopy", "exit 0")

    result = run(project, "save-setting.sh", "ANTHROPIC_API_KEY", ENV_FILE=".env.roam")

    assert result.returncode == 0, result.stderr
    assert (project / ".env.roam").read_text() == f"ANTHROPIC_API_KEY={'x' * 40}\n"
    assert (project / ".env.host").read_text() == "HCLOUD_TOKEN=\n"


def test_setup_does_not_ask_for_optional_settings(project: Path) -> None:
    (project / ".env.host").write_text("ACME_EMAIL=\nNOTION_TOKEN=\n")

    output = run(project, "setup.sh").stdout

    assert "ACME_EMAIL" in output
    assert "NOTION_TOKEN" not in output


def test_a_lost_connection_does_not_count_as_refused(project: Path) -> None:
    stand_in(project, "terraform", "echo 192.0.2.1")
    stand_in(project, "uv", "echo a.example")
    stand_in(project, "curl", "exit 0")
    stand_in(project, "nc", "exit 1")
    stand_in(project, "ssh", '[[ "$*" != *"sudo -u agent"* ]] || exit 255')

    result = run(project, "verify.sh")

    assert result.returncode == 1
    assert "FAIL  agent cannot become root" in result.stdout


def test_a_failed_upload_leaves_no_secrets_on_the_server(project: Path) -> None:
    server = project / "server"
    server.mkdir()
    stand_in(project, "terraform", "echo 192.0.2.1")
    stand_in(project, "dig", "echo 192.0.2.1")
    stand_in(
        project,
        "uv",
        'mkdir -p "${@: -1}"; echo UI_HOST=a.example > "${@: -1}/edge.env"',
    )
    stand_in(project, "sudo", f'exec "${{@//\\/root/{server}}}"')
    stand_in(project, "ssh", 'head -c 60 | bash -c "${@: -1}"')

    result = run(project, "deploy.sh")

    assert result.returncode != 0
    assert list(server.iterdir()) == []


def planned(target: str) -> str:
    return subprocess.run(
        ["make", "-n", target], cwd=PROJECT, capture_output=True, text=True, check=True
    ).stdout


def test_settings_are_checked_before_anything_is_billed() -> None:
    commands = planned("up")

    assert commands.index("harness.settings") < commands.index("infra/tf apply")


def test_destroy_works_in_a_fresh_checkout() -> None:
    commands = planned("destroy")

    assert commands.index("infra/tf init") < commands.index("infra/tf destroy")


def test_adds_a_rule_when_the_existing_one_cannot_be_read(project: Path) -> None:
    output, added = protect(project, [ADMIN], STRICT, ruleset_id=9)

    assert output.startswith("added")
    assert added
