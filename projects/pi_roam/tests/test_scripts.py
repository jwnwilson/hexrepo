"""Runs the real scripts in a copy of the projects, with stand-ins for the
commands that would reach the cluster."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from dotenv import dotenv_values

from harness.settings import APP_KEY_FILE, NOTION, required_names

PROJECT = Path(__file__).resolve().parents[1]
OPENHANDS = PROJECT.parent / "openhands"
UI_HOST = "roam.jwnwilson.co.uk"
CLAUDE_KEY = "sk-ant-" + "k" * 40
DIGEST = "sha256:" + "a" * 64
OTHER_DIGEST = "sha256:" + "b" * 64
RUNNING_IMAGE = f"ghcr.io/jwnwilson/pi-roam:1.0.0@{DIGEST}"
SHARED = tuple(
    name
    for name in required_names({}, "roam")
    if name not in {"UI_HOST", "OAUTH2_PROXY_COOKIE_SECRET", "ANTHROPIC_API_KEY"}
)
HOST_ENV = {name: f"value-{name.lower()}" for name in SHARED} | {
    "ALLOWED_EMAIL": "me@example.com",
    "OAUTH2_PROXY_COOKIE_SECRET": "c" * 32,
    "HCLOUD_TOKEN": "hetzner",
}
ROAM_ENV = {
    **{name: HOST_ENV[name] for name in SHARED},
    "UI_HOST": UI_HOST,
    "OAUTH2_PROXY_COOKIE_SECRET": "d" * 32,
    "ANTHROPIC_API_KEY": CLAUDE_KEY,
}


def write_env(path: Path, env: dict[str, str]) -> None:
    path.write_text("".join(f"{name}={value}\n" for name, value in env.items()))


def stand_in(project: Path, name: str, script: str) -> None:
    path = project / "bin" / name
    path.write_text(f"#!/bin/bash\n{script}\n")
    path.chmod(0o755)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for source in (OPENHANDS, PROJECT):
        target = tmp_path / source.name
        for folder in ("scripts", "src", "infra"):
            if (source / folder).exists():
                ignored = shutil.ignore_patterns(".terraform", "*.tfstate*", "*.tfvars")
                shutil.copytree(source / folder, target / folder, ignore=ignored)
        for name in ("pyproject.toml", "uv.lock"):
            shutil.copy(source / name, target / name)
        # Both use the environment these tests run in
        (target / ".venv").symlink_to(PROJECT / ".venv")
    write_env(tmp_path / "openhands/.env.host", HOST_ENV)
    (tmp_path / "openhands" / APP_KEY_FILE).write_text("key")
    path = tmp_path / PROJECT.name
    (path / "bin").mkdir()
    return path


def run(project: Path, script: str, *args: str, **env: str) -> tuple[int, str]:
    path = f"{project / 'bin'}{os.pathsep}{os.environ['PATH']}"
    result = subprocess.run(
        [project / "scripts" / script, *args],
        env={
            **os.environ,
            "PATH": path,
            "UV_NO_SYNC": "1",
            "RUNNING_IMAGE": RUNNING_IMAGE,
            **env,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr


def test_setup_shares_the_accounts_but_not_the_secrets(project: Path) -> None:
    code, output = run(project, "setup.sh")

    env = dotenv_values(project / ".env.roam")
    assert code == 0, output
    assert env["UI_HOST"] == UI_HOST
    assert env["ANTHROPIC_API_KEY"] == ""
    assert "HCLOUD_TOKEN" not in env
    assert {name: env[name] for name in SHARED} == {n: HOST_ENV[n] for n in SHARED}
    cookie = env["OAUTH2_PROXY_COOKIE_SECRET"] or ""
    assert len(cookie) == 32
    assert cookie != HOST_ENV["OAUTH2_PROXY_COOKIE_SECRET"]
    assert cookie not in output
    assert (project / ".env.roam").stat().st_mode & 0o777 == 0o600
    assert (project / APP_KEY_FILE).read_text() == "key"
    assert "make secret NAME=ANTHROPIC_API_KEY" in output


def test_setup_never_replaces_existing_settings(project: Path) -> None:
    write_env(project / ".env.roam", ROAM_ENV)
    before = (project / ".env.roam").read_text()

    code, output = run(project, "setup.sh")

    assert code == 0, output
    assert (project / ".env.roam").read_text().startswith(before)
    assert "make secret" not in output


def test_setup_makes_room_for_the_notion_settings_once(project: Path) -> None:
    write_env(project / ".env.roam", {**ROAM_ENV, "NOTION_TOKEN": "ntn_1"})
    # As some editors leave it
    edited = (project / ".env.roam").read_text().rstrip("\n")
    (project / ".env.roam").write_text(edited)

    run(project, "setup.sh")
    run(project, "setup.sh")

    lines = (project / ".env.roam").read_text().splitlines()
    assert [line for line in lines if line.startswith("NOTION")] == [
        "NOTION_TOKEN=ntn_1",
        "NOTION_DATABASE_ID=",
        "NOTION_VIEW_ID=",
    ]


def test_setup_leaves_nothing_behind_when_a_setting_is_missing(project: Path) -> None:
    write_env(project.parent / "openhands/.env.host", {**HOST_ENV, "AUTH0_DOMAIN": ""})

    code, output = run(project, "setup.sh")

    assert code == 1
    assert "AUTH0_DOMAIN" in output
    assert not (project / ".env.roam").exists()


# Renders manifests for real, and records anything that would reach the cluster
KUBECTL = r"""
here=$(dirname "$0")
case "$*" in
  kustomize*|*--dry-run=client*) exec "REAL_KUBECTL" "$@" ;;
esac
echo "$*" >> "$here/calls"
case "$*" in
  "get node desktop-worker-01"*) exit "${NODE_EXIT:-0}" ;;
  "get endpointslices"*) echo "${API_ADDRESS-203.0.113.7}" ;;
  "create -f - -o jsonpath"*) 
    # One answer for each question
    sed -n "s/^kind: .*/${AGENT_ALLOWED-false} /p" ;;
  "get statefulset roam "*image*) echo "${RUNNING_IMAGE-}" ;;
  "get statefulset roam "*) echo "${SECRETS_VERSION-}" ;;
  "logs "*) echo "Open http://127.0.0.1:8799/_pi-roam/sign-in/owner/#abc123 now" ;;
  *"pi-roam login --link"*)
    echo "Open http://127.0.0.1:8799/_pi-roam/sign-in/owner/#abc123" ;;
  "apply -f -")
    content=$(cat)
    if [[ -n "${REJECT:-}" && "$content" == *"$REJECT"* ]]; then exit 1; fi
    echo "$content" >> "$here/applied" ;;
esac
"""


@pytest.fixture
def cluster(project: Path) -> Path:
    real = shutil.which("kubectl")
    assert real, "kubectl is needed to render the manifests"
    stand_in(project, "kubectl", KUBECTL.replace("REAL_KUBECTL", real))
    write_env(project / ".env.roam", ROAM_ENV)
    (project / APP_KEY_FILE).write_text("key")
    return project


def recorded(project: Path, name: str) -> str:
    path = project / "bin" / name
    return path.read_text() if path.exists() else ""


def test_deploy_applies_everything_and_shows_no_secret(cluster: Path) -> None:
    code, output = run(cluster, "deploy.sh")

    assert code == 0, output
    for expected in ("name: github-app-key", "name: login-emails", "kind: StatefulSet"):
        assert expected in recorded(cluster, "applied")
    shown = output + recorded(cluster, "calls")
    assert CLAUDE_KEY not in shown
    assert ROAM_ENV["OAUTH2_PROXY_CLIENT_SECRET"] not in shown


def test_deploy_opens_the_network_to_the_kubernetes_api_only(cluster: Path) -> None:
    run(cluster, "deploy.sh")

    assert "cidr: 203.0.113.7/32" in recorded(cluster, "applied")
    assert "KUBERNETES_API" not in recorded(cluster, "applied")


def test_deploy_changes_nothing_without_an_api_address(cluster: Path) -> None:
    code, output = run(cluster, "deploy.sh", API_ADDRESS="")

    assert code == 1
    assert "Expected one address" in output
    assert "apply" not in recorded(cluster, "calls")


def test_deploy_changes_nothing_if_the_agent_would_be_an_admin(cluster: Path) -> None:
    code, output = run(cluster, "deploy.sh", AGENT_ALLOWED="true")

    assert code == 1
    assert "permissions" in output
    assert "apply" not in recorded(cluster, "calls")


# Pi Roam, its login and the sandboxes, then a preview for each sandbox
RESTARTED = 3 + int((PROJECT / "infra/app/sandbox-count").read_text())


def secrets_versions(project: Path) -> list[str]:
    return re.findall(r"pi-roam/secrets: (\w+)", recorded(project, "applied"))


def test_deploy_only_restarts_pods_when_a_secret_changed(cluster: Path) -> None:
    run(cluster, "deploy.sh")
    run(cluster, "deploy.sh")
    write_env(cluster / ".env.roam", {**ROAM_ENV, "ANTHROPIC_API_KEY": "n" * 40})
    run(cluster, "deploy.sh")

    # Kubernetes restarts a pod when this changes. Each deploy sets it on all.
    versions = secrets_versions(cluster)
    first, third = versions[0], versions[-1]
    assert versions == [first] * 2 * RESTARTED + [third] * RESTARTED
    assert third != first
    assert len(first) == 64


def test_deploy_saves_or_removes_the_notion_settings(cluster: Path) -> None:
    run(cluster, "deploy.sh")
    without = recorded(cluster, "calls"), recorded(cluster, "applied")
    env = ROAM_ENV | dict.fromkeys(NOTION, "ntn-secret")
    write_env(cluster / ".env.roam", env)
    code, output = run(cluster, "deploy.sh")

    assert "delete secret roam-notion" in without[0]
    assert "name: roam-notion" not in without[1]
    assert code == 0, output
    assert "name: roam-notion" in recorded(cluster, "applied")
    assert "ntn-secret" not in output + recorded(cluster, "calls")
    # They are read before every pass, so running sessions aren't interrupted
    assert len(set(secrets_versions(cluster))) == 1


def test_deploy_needs_the_claude_key(cluster: Path) -> None:
    write_env(cluster / ".env.roam", {**ROAM_ENV, "ANTHROPIC_API_KEY": ""})

    code, output = run(cluster, "deploy.sh")

    assert code == 1
    assert "ANTHROPIC_API_KEY" in output
    assert recorded(cluster, "calls") == ""


def test_deploy_stops_on_another_cluster(cluster: Path) -> None:
    code, output = run(cluster, "deploy.sh", NODE_EXIT="1")

    assert code == 1
    assert "desktop-worker-01" in output
    assert recorded(cluster, "applied") == ""


def test_deploy_stops_when_the_address_differs(cluster: Path) -> None:
    write_env(cluster / ".env.roam", {**ROAM_ENV, "UI_HOST": "x.jwnwilson.co.uk"})

    code, output = run(cluster, "deploy.sh")

    assert code == 1
    assert "ingress.yaml" in output
    assert recorded(cluster, "applied") == ""


def deployed_images(project: Path) -> list[str]:
    return re.findall(r"image: ghcr.io/jwnwilson/(\S+)", recorded(project, "applied"))


@pytest.mark.parametrize(
    ("env", "digest"), [({}, DIGEST), ({"IMAGE_DIGEST": OTHER_DIGEST}, OTHER_DIGEST)]
)
def test_deploy_keeps_the_running_image_unless_given_another(
    cluster: Path, env: dict[str, str], digest: str
) -> None:
    code, output = run(cluster, "deploy.sh", **env)

    assert code == 0, output
    # Pi Roam's, and two containers in each sandbox
    assert deployed_images(cluster) == [f"pi-roam:1.12.0@{digest}"] * 3


@pytest.mark.parametrize(
    "env",
    [
        {"RUNNING_IMAGE": ""},
        {"RUNNING_IMAGE": "ghcr.io/jwnwilson/pi-roam:1.12.0"},
        {"IMAGE_DIGEST": "latest"},
        {"IMAGE_DIGEST": ""},
    ],
    ids=["first install", "running without a digest", "not a digest", "lost digest"],
)
def test_deploy_stops_without_an_exact_image(
    cluster: Path, env: dict[str, str]
) -> None:
    code, output = run(cluster, "deploy.sh", **env)

    assert code == 1
    assert "IMAGE_DIGEST" in output
    assert recorded(cluster, "applied") == ""


def test_github_deploys_without_the_secrets(cluster: Path) -> None:
    """A different version would restart Pi Roam, or hide a later change."""
    (cluster / ".env.roam").unlink()
    (cluster / APP_KEY_FILE).unlink()

    code, output = run(cluster, "deploy.sh", "--keep-secrets", SECRETS_VERSION="c" * 64)

    assert code == 0, output
    assert secrets_versions(cluster) == ["c" * 64] * RESTARTED
    assert "kind: Secret" not in recorded(cluster, "applied")
    assert "delete" not in recorded(cluster, "calls")


def test_github_deploy_needs_an_earlier_install(cluster: Path) -> None:
    code, output = run(cluster, "deploy.sh", "--keep-secrets")

    assert code == 1
    assert "make deploy" in output
    assert recorded(cluster, "applied") == ""


def test_deploy_stops_when_the_cluster_refuses_a_secret(cluster: Path) -> None:
    code, _ = run(cluster, "deploy.sh", REJECT="name: login-emails")

    assert code == 1
    assert "kind: StatefulSet" not in recorded(cluster, "applied")


def test_logs_hide_the_owner_link(cluster: Path) -> None:
    code, output = run(cluster, "logs.sh")

    assert code == 0, output
    assert "abc123" not in output
    assert "/sign-in/owner/<hidden> now" in output


def test_login_link_has_the_public_address(cluster: Path) -> None:
    code, output = run(cluster, "login-link.sh")

    assert code == 0, output
    assert f"https://{UI_HOST}/_pi-roam/sign-in/owner/#abc123" in output
    assert "127.0.0.1" not in output
