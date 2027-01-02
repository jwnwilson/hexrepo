"""Runs the real K3s scripts in a copy of the project, with stand-ins for the
commands that would reach the cluster."""

import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest
from dotenv import dotenv_values

from harness.settings import (
    APP_KEY_FILE,
    APPROVER,
    APPROVER_KEY_FILE,
    NOTION,
    REQUIRED,
)

PROJECT = Path(__file__).parents[1]
UI_HOST = "agents.jwnwilson.co.uk"
HOST_ENV = {name: f"value-{name.lower()}" for name in REQUIRED} | {
    "ALLOWED_EMAIL": "me@example.com,you@example.com",
    "HCLOUD_TOKEN": "hetzner",
}
STAND_INS = PROJECT / "tests/stand_ins"
NOTION_ENV = {name: f"value-{name.lower()}" for name in NOTION}
NEW_SECRETS = ("OAUTH2_PROXY_COOKIE_SECRET", "LOCAL_BACKEND_API_KEY")


def write_env(path: Path, env: dict[str, str]) -> None:
    path.write_text("".join(f"{name}={value}\n" for name, value in env.items()))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folders = ("scripts", "src", "apps", "infra/agent", "infra/k3s/app", "infra/host")
    skip = shutil.ignore_patterns("node_modules")
    for folder in folders:
        shutil.copytree(PROJECT / folder, tmp_path / folder, ignore=skip)
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy(PROJECT / name, tmp_path / name)
    (tmp_path / ".venv").symlink_to(PROJECT / ".venv")
    (tmp_path / "bin").mkdir()
    write_env(tmp_path / ".env.host", HOST_ENV)
    (tmp_path / APP_KEY_FILE).write_text("key")
    return tmp_path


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


def test_setup_shares_the_accounts_but_not_the_secrets(project: Path) -> None:
    result = run(project, "k3s-setup.sh")

    env = dotenv_values(project / ".env.k3s")
    assert result.returncode == 0, result.stderr
    assert env["UI_HOST"] == UI_HOST
    assert "HCLOUD_TOKEN" not in env
    for name in set(REQUIRED) - {"UI_HOST", *NEW_SECRETS}:
        assert env[name] == HOST_ENV[name]
    for name in NEW_SECRETS:
        value = env[name] or ""
        assert len(value) >= 32
        assert value != HOST_ENV[name]
        assert value not in result.stdout + result.stderr
    assert (project / ".env.k3s").stat().st_mode & 0o777 == 0o600


def test_setup_never_replaces_existing_settings(project: Path) -> None:
    run(project, "k3s-setup.sh")
    before = (project / ".env.k3s").read_text()

    assert run(project, "k3s-setup.sh").returncode == 0
    assert (project / ".env.k3s").read_text() == before


def test_setup_leaves_nothing_behind_when_a_setting_is_missing(project: Path) -> None:
    write_env(project / ".env.host", {**HOST_ENV, "AUTH0_DOMAIN": ""})

    result = run(project, "k3s-setup.sh")

    assert result.returncode == 1
    assert "AUTH0_DOMAIN" in result.stderr
    assert not (project / ".env.k3s").exists()


def test_setup_adds_notion_settings_that_came_later(project: Path) -> None:
    run(project, "k3s-setup.sh")
    before = (project / ".env.k3s").read_text().rstrip("\n")
    (project / ".env.k3s").write_text(before)
    write_env(project / ".env.host", HOST_ENV | NOTION_ENV)

    result = run(project, "k3s-setup.sh")
    run(project, "k3s-setup.sh")

    assert result.returncode == 0, result.stderr
    added = "".join(f"{name}={value}\n" for name, value in NOTION_ENV.items())
    assert (project / ".env.k3s").read_text() == f"{before}\n{added}"
    assert not any(value in result.stdout for value in NOTION_ENV.values())


# Renders manifests for real, and records anything that would reach the cluster
KUBECTL = r"""
here=$(dirname "$0")
real=REAL_KUBECTL
case "$*" in
  kustomize*|*--dry-run=client*) exec "$real" "$@" ;;
esac
echo "$*" >> "$here/calls"
if [[ -n "${EXEC_FAILS:-}" && "$*" == *"$EXEC_FAILS"* ]]; then exit 1; fi
case "$*" in
  "get node desktop-worker-01"*) exit "${NODE_EXIT:-0}" ;;
  "get endpointslices"*) echo "${API_ADDRESS-203.0.113.7}" ;;
  "create -f - -o jsonpath"*) 
    # One answer for each question
    sed -n "s/^kind: .*/${AGENT_ALLOWED-false} /p" ;;
  "wait "*) exit "${PULL_EXIT:-0}" ;;
  "rollout status"*deployment/board*) exit "${BOARD_EXIT:-0}" ;;
  "rollout status"*statefulset/canvas*) exit "${CANVAS_EXIT:-0}" ;;
  "rollout status"*deployment/harness-helper*) exit "${HELPER_EXIT:-0}" ;;
  "get secret canvas github-app github-app-key "*) printf %s "${VERSIONS-11 12 13}" ;;
  "exec -i "*) cat > "$here/sent.tar"; exit "${SEND_EXIT:-0}" ;;
  "get secret login "*) printf %s "${CLUSTER_HOST-UI_HOST}" | base64 ;;
  "get secret "*) exit "${SECRETS_EXIT:-0}" ;;
  "apply "*"-f -")
    content=$(cat)
    if [[ -n "${REJECT:-}" && "$content" == *"$REJECT"* ]]; then exit 1; fi
    echo "$content" >> "$here/applied"
    echo "secret/x ${SECRET_STATE:-unchanged}" ;;
esac
"""


@pytest.fixture
def cluster(project: Path) -> Path:
    real = shutil.which("kubectl")
    assert real, "kubectl is needed to render the manifests"
    path = project / "bin/kubectl"
    stand_in = KUBECTL.replace("REAL_KUBECTL", real).replace("UI_HOST", UI_HOST)
    path.write_text(f"#!/bin/bash\n{stand_in}")
    path.chmod(0o755)
    write_env(project / ".env.k3s", {**HOST_ENV, "UI_HOST": UI_HOST})
    return project


def calls(project: Path) -> str:
    path = project / "bin/calls"
    return path.read_text() if path.exists() else ""


def applied(project: Path) -> str:
    path = project / "bin/applied"
    return path.read_text() if path.exists() else ""


def test_deploy_applies_everything(cluster: Path) -> None:
    result = run(cluster, "k3s-deploy.sh")

    assert result.returncode == 0, result.stderr
    for expected in ("name: github-app-key", "name: login-emails", "kind: StatefulSet"):
        assert expected in applied(cluster)


def test_deploy_downloads_the_images_before_it_stops_anything(cluster: Path) -> None:
    result = run(cluster, "k3s-deploy.sh")
    steps = calls(cluster).splitlines()
    downloaded = next(n for n, step in enumerate(steps) if step.startswith("wait "))

    assert result.returncode == 0, result.stderr
    assert downloaded < steps.index("apply -f -")

    # GitHub does only this before it waits for the agents
    (cluster / "bin/applied").unlink()
    only = run(cluster, "k3s-deploy.sh", "--keep-secrets", "--only-download")
    assert only.returncode == 0, only.stderr
    assert calls(cluster).count("\nwait ") == 2
    assert applied(cluster) == ""

    assert run(cluster, "k3s-deploy.sh", PULL_EXIT="1").returncode == 1
    # Not even a secret, or the next deploy wouldn't see that it changed
    assert applied(cluster) == ""


FIRST, LAST = "apply -l app!=harness-helper -f -", "apply -l app=harness-helper -f -"
CANVAS_READY = "rollout status -n openhands statefulset/canvas"


def test_a_new_helper_starts_after_an_old_one_has_gone(cluster: Path) -> None:
    """OpenHands' pod had the helper in it once. Two at the same time could start
    the same task, so that pod has to be replaced first."""
    result = run(cluster, "k3s-deploy.sh")
    made = calls(cluster)

    assert result.returncode == 0, result.stderr
    assert made.index(FIRST) < made.index(CANVAS_READY) < made.index(LAST)

    (cluster / "bin/calls").unlink()
    assert run(cluster, "k3s-deploy.sh", CANVAS_EXIT="1").returncode == 1
    assert FIRST in calls(cluster)
    assert LAST not in calls(cluster)


def test_a_helper_that_does_not_start_fails_the_deploy(cluster: Path) -> None:
    result = run(cluster, "k3s-deploy.sh", HELPER_EXIT="1")

    assert result.returncode == 1
    assert "harness helper did not start" in result.stderr


def test_deploy_opens_the_network_to_the_kubernetes_api_only(cluster: Path) -> None:
    run(cluster, "k3s-deploy.sh")

    assert "cidr: 203.0.113.7/32" in applied(cluster)
    assert "KUBERNETES_API" not in applied(cluster)


@pytest.mark.parametrize("address", ["", "203.0.113.7 203.0.113.8"])
def test_deploy_changes_nothing_without_one_api_address(
    cluster: Path, address: str
) -> None:
    result = run(cluster, "k3s-deploy.sh", API_ADDRESS=address)

    assert result.returncode == 1
    assert "Expected one address" in result.stderr
    assert "apply" not in calls(cluster)


@pytest.mark.parametrize("answer", ["true", ""], ids=["admin", "unclear answer"])
def test_deploy_changes_nothing_if_the_agent_would_have_too_much_access(
    cluster: Path, answer: str
) -> None:
    result = run(cluster, "k3s-deploy.sh", AGENT_ALLOWED=answer)

    assert result.returncode == 1
    assert "permissions" in result.stderr
    assert "apply" not in calls(cluster)


def test_deploy_never_shows_a_secret(cluster: Path) -> None:
    result = run(cluster, "k3s-deploy.sh")

    shown = result.stdout + result.stderr + calls(cluster)
    assert HOST_ENV["OAUTH2_PROXY_CLIENT_SECRET"] not in shown
    assert HOST_ENV["LOCAL_BACKEND_API_KEY"] not in shown


@pytest.mark.parametrize(("state", "restarts"), [("unchanged", 0), ("configured", 1)])
def test_deploy_only_interrupts_work_when_a_secret_changed(
    cluster: Path, state: str, restarts: int
) -> None:
    run(cluster, "k3s-deploy.sh", SECRET_STATE=state)

    assert calls(cluster).count("rollout restart") == restarts


def test_a_changed_secret_reaches_the_helper_even_after_a_failed_deploy(
    cluster: Path,
) -> None:
    """The next deploy no longer sees that a secret changed, but its version stays new."""
    env = {"SECRET_STATE": "configured", "CANVAS_EXIT": "1"}
    assert run(cluster, "k3s-deploy.sh", **env).returncode == 1
    assert LAST not in calls(cluster)

    assert run(cluster, "k3s-deploy.sh").returncode == 0
    assert "secret-versions: 11 12 13" in applied(cluster)


@pytest.mark.parametrize("versions", ["", "11 12"])
def test_the_helper_is_left_alone_if_its_secrets_are_unknown(
    cluster: Path, versions: str
) -> None:
    result = run(cluster, "k3s-deploy.sh", VERSIONS=versions)

    assert result.returncode == 1
    assert "versions of the harness helper's secrets" in result.stderr
    assert LAST not in calls(cluster)


def test_deploy_stops_before_the_cluster_when_a_setting_is_missing(
    cluster: Path,
) -> None:
    env = {**HOST_ENV, "UI_HOST": UI_HOST, "OAUTH2_PROXY_CLIENT_SECRET": ""}
    write_env(cluster / ".env.k3s", env)

    result = run(cluster, "k3s-deploy.sh")

    assert result.returncode == 1
    assert "OAUTH2_PROXY_CLIENT_SECRET" in result.stderr
    assert calls(cluster) == ""


def test_deploy_stops_on_another_cluster(cluster: Path) -> None:
    result = run(cluster, "k3s-deploy.sh", NODE_EXIT="1")

    assert result.returncode == 1
    assert "desktop-worker-01" in result.stderr
    assert applied(cluster) == ""


def test_deploy_stops_when_the_address_differs(cluster: Path) -> None:
    write_env(cluster / ".env.k3s", {**HOST_ENV, "UI_HOST": "other.jwnwilson.co.uk"})

    result = run(cluster, "k3s-deploy.sh")

    assert result.returncode == 1
    assert "ingress.yaml" in result.stderr
    assert applied(cluster) == ""


def test_deploy_stops_when_the_cluster_refuses_a_secret(cluster: Path) -> None:
    result = run(cluster, "k3s-deploy.sh", REJECT="name: login-emails")

    assert result.returncode == 1
    assert "kind: StatefulSet" not in applied(cluster)


def test_deploy_installs_the_app_when_openhands_is_ready(cluster: Path) -> None:
    result = run(cluster, "k3s-deploy.sh")

    made = calls(cluster)
    assert result.returncode == 0, result.stderr
    ready = made.index("rollout status -n openhands statefulset/canvas")
    assert (
        ready
        < made.index("harness.canvas_app chat-extras task-board")
        < made.index("harness.weekly_review")
    )


def test_deploy_sends_only_what_openhands_needs_of_each_app(cluster: Path) -> None:
    """They aren't mounted, or a change to a page would restart OpenHands."""
    result = run(cluster, "k3s-deploy.sh")
    with tarfile.open(cluster / "bin/sent.tar") as sent:
        files = {member.name for member in sent if member.isfile()}

    made = calls(cluster)
    assert result.returncode == 0, result.stderr
    assert made.index("exec -i") < made.index("harness.canvas_app")
    expected = set()
    for name in ("chat-extras", "task-board"):
        manifest = json.loads(
            (PROJECT / "apps" / name / "canvas-extension.json").read_text()
        )
        needed = ["canvas-extension.json", manifest["entrypoint"], manifest.get("icon")]
        expected |= {f"{name}/{file.removeprefix('./')}" for file in needed if file}
    assert files == expected


@pytest.mark.parametrize(
    "env", [{"EXEC_FAILS": "harness.canvas_app"}, {"SEND_EXIT": "1"}]
)
def test_a_page_that_was_not_installed_fails_the_deploy_at_the_end(
    cluster: Path, env: dict[str, str]
) -> None:
    """Otherwise the old page would stay, and nobody would notice."""
    result = run(cluster, "k3s-deploy.sh", **env)

    assert result.returncode == 1
    assert "were not installed" in result.stderr
    assert "Deployed." not in result.stdout
    assert LAST in calls(cluster)
    assert "harness.weekly_review" in calls(cluster)


def test_a_weekly_review_that_is_not_scheduled_does_not_fail_the_deploy(
    cluster: Path,
) -> None:
    result = run(cluster, "k3s-deploy.sh", EXEC_FAILS="harness.weekly_review")

    assert result.returncode == 0
    assert "weekly skills review was not scheduled" in result.stderr


def test_a_board_that_does_not_start_does_not_fail_the_deploy(cluster: Path) -> None:
    result = run(cluster, "k3s-deploy.sh", BOARD_EXIT="1")

    assert result.returncode == 0
    assert "The task board did not start" in result.stderr
    assert "harness.weekly_review" in calls(cluster)


def test_deploy_only_sets_up_notion_when_it_has_settings(cluster: Path) -> None:
    saved = "metadata:\n  name: notion\n"
    run(cluster, "k3s-deploy.sh")
    assert "delete secret notion -n openhands --ignore-not-found" in calls(cluster)
    assert saved not in applied(cluster)

    write_env(cluster / ".env.k3s", {**HOST_ENV, **NOTION_ENV, "UI_HOST": UI_HOST})
    result = run(cluster, "k3s-deploy.sh")

    assert result.returncode == 0, result.stderr
    assert saved in applied(cluster)
    assert calls(cluster).count("delete secret notion") == 1


def test_deploy_only_sets_up_the_approver_when_it_has_settings(cluster: Path) -> None:
    saved = "metadata:\n  name: approver-key\n"
    run(cluster, "k3s-deploy.sh")
    gone = "delete secret approver approver-key -n openhands --ignore-not-found"
    assert gone in calls(cluster)
    assert saved not in applied(cluster)

    env = {**HOST_ENV, **NOTION_ENV, **dict.fromkeys(APPROVER, "12")}
    write_env(cluster / ".env.k3s", {**env, "UI_HOST": UI_HOST})
    (cluster / APPROVER_KEY_FILE).write_text("approver key")
    result = run(cluster, "k3s-deploy.sh")

    assert result.returncode == 0, result.stderr
    assert saved in applied(cluster)
    assert calls(cluster).count(gone) == 1


def test_github_deploys_without_the_secrets(cluster: Path) -> None:
    """GitHub has none of them, so it must leave the ones on the cluster alone."""
    (cluster / ".env.k3s").unlink()
    (cluster / APP_KEY_FILE).unlink()

    result = run(cluster, "k3s-deploy.sh", "--keep-secrets")

    assert result.returncode == 0, result.stderr
    assert "kind: StatefulSet" in applied(cluster)
    assert "kind: Secret" not in applied(cluster)
    assert "delete secret" not in calls(cluster)
    assert "rollout restart" not in calls(cluster)
    assert f"https://{UI_HOST}" in result.stdout


@pytest.mark.parametrize(
    ("option", "env", "message"),
    [
        ("--keep-secrets", {"SECRETS_EXIT": "1"}, "make k3s-deploy"),
        ("--keep-secrets", {"CLUSTER_HOST": "old.example.com"}, "k3s-deploy"),
        ("--keep-secrets", {"AGENT_ALLOWED": "true"}, "permissions"),
        ("--keep-secret", {}, "Usage"),
    ],
    ids=["never installed", "address changed", "agent is an admin", "unknown option"],
)
def test_github_deploy_changes_nothing_when_it_cannot_be_right(
    cluster: Path, option: str, env: dict[str, str], message: str
) -> None:
    result = run(cluster, "k3s-deploy.sh", option, **env)

    assert result.returncode == 1
    assert message in result.stderr
    assert "apply" not in calls(cluster)


# Runs the checks that the agent is blocked, locally: nc answers for the hosts in
# OPEN. The addresses are for documentation, so they are never real.
VERIFY_STAND_INS = {
    "curl": "echo 302",
    "kubectl": """case "$1 $2" in
  "get endpointslices") echo 192.0.2.20; exit ;;
  "get node") echo 192.0.2.10; exit ;;
  "get deployment") echo deployment.apps/ingress; exit ;;
  "get pod" | "get service") echo 192.0.2.30; exit ;;
esac
[[ -z "${EXEC_EXIT:-}" ]] || exit "$EXEC_EXIT"
[[ "${@: -1}" == *"nc -z"* ]] || exit 0
exec sh -c "${@: -1}"
""",
    "docker": 'exec sh -c "${@: -1}"',
    "nc": '[[ " $OPEN " == *" $4 "* ]]',
}


@pytest.mark.parametrize(
    ("open_hosts", "exec_exit", "line"),
    [
        ("api.github.com", "", "ok    agent cannot reach the router"),
        (
            "api.github.com 192.0.2.1",
            "",
            "FAIL  agent reached the router, which should be blocked",
        ),
        (
            "",
            "",
            (
                "FAIL  could not check the router: GitHub did not answer, "
                "so the network may be down. Run again"
            ),
        ),
        (
            "api.github.com",
            "1",
            "FAIL  could not check the router: kubectl or Docker failed",
        ),
    ],
    ids=["blocked", "reached", "network down", "kubectl failed"],
)
def test_verify_says_why_the_agent_was_not_blocked(
    project: Path, open_hosts: str, exec_exit: str, line: str
) -> None:
    """A network blip must not look like a hole in the network block."""
    shared = "raspberry_kube/scripts"
    shutil.copytree(
        PROJECT.parent / shared, project.parent / shared, dirs_exist_ok=True
    )
    for name, script in VERIFY_STAND_INS.items():
        (project / "bin" / name).write_text(f"#!/bin/bash\n{script}\n")
        (project / "bin" / name).chmod(0o755)

    result = run(project, "k3s-verify.sh", OPEN=open_hosts, EXEC_EXIT=exec_exit)

    assert line in result.stdout.splitlines(), result.stdout + result.stderr
    assert (result.returncode == 0) is line.startswith("ok")


def resume(
    folder: Path, target: str, *options: str, **stand_ins: str
) -> tuple[int, str]:
    """Runs a real Makefile target, with these programs replaced."""
    shutil.copy(PROJECT / "Makefile", folder)
    for name, script in stand_ins.items():
        (folder / name).write_text(f"#!/bin/bash\n{script}\n")
        (folder / name).chmod(0o755)
    result = subprocess.run(
        ["make", target, "SSH=echo ssh:", *options],
        cwd=folder,
        env={**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout


def terraform(resources: str = "", address: str = "") -> str:
    """Answers like Terraform, which prints nothing for an output it has lost."""
    return f"""case "$*" in
  *"state list") printf '{resources}' ;;
  *"output -raw server_ip") printf '{address}' ;;
esac"""


SERVER = r"hcloud_firewall.host\nhcloud_server.host\n"


@pytest.mark.parametrize(
    ("answers", "has_state", "ssh", "pauses_hetzner", "switches_on"),
    [
        (terraform(SERVER, "192.0.2.1"), True, "echo ssh:", True, True),
        (terraform(SERVER, "192.0.2.1"), True, "false", False, False),
        (terraform(SERVER), True, "echo ssh:", False, False),
        (terraform(), True, "echo ssh:", False, True),
        ("exit 1", False, "echo ssh:", False, False),
        ("exit 1", True, "echo ssh:", False, False),
    ],
    ids=[
        "exists",
        "cannot be reached",
        "was half deleted",
        "was deleted",
        "no record here",
        "cannot tell",
    ],
)
def test_the_cluster_only_takes_tasks_when_hetzner_does_not(
    tmp_path: Path,
    answers: str,
    has_state: bool,
    ssh: str,
    pauses_hetzner: bool,
    switches_on: bool,
) -> None:
    """With both on, two agents would take the same task."""
    if has_state:
        (tmp_path / "infra/tf").mkdir(parents=True)
        (tmp_path / "infra/tf/terraform.tfstate").touch()
    code, done = resume(
        tmp_path,
        "k3s-notion-resume",
        f"SSH={ssh}",
        terraform=answers,
        kubectl='echo "kubectl: $*"',
    )

    assert ("Paused on the Hetzner server" in done) is pauses_hetzner
    assert ("touch /var/lib/notion-station/on" in done) is switches_on
    assert (code == 0) is switches_on
    if pauses_hetzner:
        assert done.index("ssh:") < done.index("touch")


def test_the_cluster_takes_tasks_when_there_was_never_a_hetzner_server(
    tmp_path: Path,
) -> None:
    code, done = resume(
        tmp_path,
        "k3s-notion-resume",
        "HETZNER=none",
        terraform="exit 1",
        kubectl='echo "kubectl: $*"',
    )

    assert code == 0
    assert "touch /var/lib/notion-station/on" in done


@pytest.mark.parametrize(
    ("kubectl", "has_cluster", "switches_on"),
    [
        ("echo on", True, False),
        ("echo off", True, True),
        ("exit 1", True, False),
        ("exit 1", False, True),
    ],
    ids=["on", "off", "cannot tell", "never set up"],
)
def test_hetzner_only_takes_tasks_when_the_cluster_does_not(
    tmp_path: Path, kubectl: str, has_cluster: bool, switches_on: bool
) -> None:
    if has_cluster:
        (tmp_path / ".env.k3s").touch()

    code, done = resume(tmp_path, "notion-resume", terraform="", kubectl=kubectl)

    assert ("touch" in done) is switches_on
    assert (code == 0) is switches_on
