"""Runs the real scripts in a copy of the projects, with stand-ins for the
commands that would reach the cluster. The fixtures are in conftest.py."""

import os
import shutil
import subprocess
from pathlib import Path

from harness.settings import APP_KEY_FILE, required_names

PROJECT = Path(__file__).resolve().parents[1]
OPENHANDS = PROJECT.parent / "openhands"
KUBE = PROJECT.parent / "raspberry_kube"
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
    "GITHUB_REPOSITORIES": "hexrepo,other",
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


def copy_projects(tmp_path: Path) -> Path:
    for source in (OPENHANDS, PROJECT):
        target = tmp_path / source.name
        for folder in ("scripts", "src", "infra", "plugin", "apps"):
            if (source / folder).exists():
                ignored = shutil.ignore_patterns(
                    ".terraform", "*.tfstate*", "*.tfvars", "node_modules"
                )
                shutil.copytree(source / folder, target / folder, ignore=ignored)
        for name in ("pyproject.toml", "uv.lock"):
            shutil.copy(source / name, target / name)
        # Both use the environment these tests run in
        (target / ".venv").symlink_to(PROJECT / ".venv")
    for folder in ("scripts", "targets"):
        shutil.copytree(KUBE / folder, tmp_path / KUBE.name / folder)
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


# Renders manifests for real, and records anything that would reach the cluster
KUBECTL = r"""
here=$(dirname "$0")
case "$*" in
  kustomize*|*--dry-run=client*) exec "REAL_KUBECTL" "$@" ;;
esac
echo "$*" >> "$here/calls"
echo "${KUBECONFIG-}" >> "$here/logins"
# As when the cluster stops answering
if [[ -n "${FAILS:-}" && "$*" == *"$FAILS"* ]]; then echo "No answer" >&2; exit 1; fi
case "$*" in
  "get nodes -o "*) echo "${NODES-InternalIP 10.0.0.7}" ;;
  "get node desktop-worker-01"*memory*|"get node factory-01"*memory*) echo "${NODE_MEMORY-16331700Ki}" ;;
  "get node desktop-worker-01"*|"get node factory-01"*) exit "${NODE_EXIT:-0}" ;;
  "get configmap agent-tasks "*) "$here/../.venv/bin/python" "$here/maps.py" get ;;
  "apply --server-side "*) "$here/../.venv/bin/python" "$here/maps.py" put "${*: -1}" ;;
  "exec roam-0 "*"sha256sum"*)
    # The pod's own command, on folders of the test
    [[ -n "${NEVER_SYNCS:-}" ]] || "$here/../.venv/bin/python" "$here/maps.py" sync
    args=()
    for one in "${@:8}"; do args+=("${one/#\/opt/$here/pod/opt}"); done
    "${args[@]}" ;;
  "exec roam-0 "*"pi-roam apply") [[ -z "${APPLY_FAILS:-}" ]] && ! grep -q "// EXITS" "$here/pod/opt/pi-plugins/agent-tasks/src/worker.ts" ;;
  "exec roam-0 "*"pi-roam plugin list")
    state=required
    if grep -q "// BROKEN" "$here/pod/opt/pi-plugins/agent-tasks/src/worker.ts"; then state="failed: server"; fi
    echo "installed  hexrepo.agent-tasks      $state      0.1.0" ;;
  "rollout status "*statefulset/roam*)
    [[ -z "${NEEDS_THE_PLUGIN:-}" ]] || ! grep -q "// BROKEN" "$here/maps.json" ;;
  "get secret preview-login "*) echo "${PREVIEW_LOGIN-secret/preview-login}" ;;
  "get configmap sandbox-settings "*) echo "${SETTINGS-}" ;;
  "get statefulset sandbox "*"-o name") echo "${SANDBOX_EXISTS-statefulset.apps/sandbox}" ;;
  "get statefulset sandbox "*image*) echo "${RUNNING_SANDBOX_IMAGE-$RUNNING_IMAGE}" ;;
  "get statefulset sandbox "*) echo "${SANDBOX_SET-2 2 sandbox-new}" ;;
  "get pod sandbox-"*)
    version=sandbox-new
    if [[ " ${OLD-} " == *" $3 "* ]] && ! grep -q "^delete pod $3 " "$here/calls"; then
      version=sandbox-old
    fi
    if [[ "$3" == "${NEVER_READY-}" ]]; then READY=False; fi
    echo "$version ${READY-True}" ;;
  "exec "*status.json*)
    # The pod's own command, on a file of the test
    script=${*: -1}
    sh -c "${script//\/home\/pi/$here/home}" ;;
  "get endpointslices"*) echo "${API_ADDRESS-203.0.113.7}" ;;
  "create -f - -o jsonpath"*) 
    # One answer for each question
    sed -n "s/^kind: .*/${AGENT_ALLOWED-false} /p" ;;
  "get statefulset roam "*image*) echo "${RUNNING_IMAGE-}" ;;
  "get statefulset roam "*) echo "${SECRETS_VERSION-}" ;;
  "wait "*) exit "${PULL_EXIT:-0}" ;;
  "logs "*) echo "Open http://127.0.0.1:8799/_pi-roam/sign-in/owner/#abc123 now" ;;
  *"pi-roam login --link"*)
    echo "Open http://127.0.0.1:8799/_pi-roam/sign-in/owner/#abc123" ;;
  "apply -f -")
    content=$(cat)
    # As the real one does for a set that had the default strategy
    if [[ "$content" == *"type: OnDelete"* && -n "${SANDBOX_EXISTS-yes}" ]] &&
      ! grep -q '^patch statefulset sandbox .*"rollingUpdate": null' "$here/calls"; then
      echo "updateStrategy.rollingUpdate: only allowed for 'RollingUpdate'" >&2
      exit 1
    fi
    if [[ -n "${REJECT:-}" && "$content" == *"$REJECT"* ]]; then exit 1; fi
    echo "$content" >> "$here/applied" ;;
esac
"""


# The config maps with the code, as the cluster and then the pod have them
MAPS = r"""
import json, os, pathlib, shutil, sys
import yaml

here = pathlib.Path(__file__).parent
folders = {
    "agent-tasks": "opt/pi-plugins/agent-tasks/src",
    **{f"rules-{one}": f"opt/harness-helper/src/harness_helper/{one}"
       for one in ("domain", "adaptor", "interactor")},
}
store = here / "maps.json"
items = json.loads(store.read_text()) if store.exists() else []
if sys.argv[1] == "get" and items:
    print(json.dumps({"kind": "List", "items": items}))
elif sys.argv[1] == "put":
    text = pathlib.Path(sys.argv[2]).read_text()
    found = [one for one in yaml.safe_load_all(text) if one]
    found = found[0]["items"] if found[0]["kind"] == "List" else found
    # Kubernetes changes them one by one, and can refuse one of them
    halfway = os.environ.get("STOPS_HALFWAY") and sys.argv[2].endswith("code.yaml")
    store.write_text(json.dumps(found[:1] + items[1:] if halfway else found))
    sys.exit(1 if halfway else 0)
elif sys.argv[1] == "sync":
    for item in items:
        folder = here / "pod" / folders[item["metadata"]["name"]]
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        for name, text in item["data"].items():
            (folder / name).write_text(text)
"""


# Knows every name, except those in NO_RECORD
DIG = r"""
[[ -z "${DIG_EXIT:-}" ]] || { echo ";; no servers could be reached"; exit "$DIG_EXIT"; }
for name in ${NO_RECORD-}; do
  if [[ "$*" == *"$name"* ]]; then exit 0; fi
done
echo 203.0.113.9
"""


def connect(project: Path) -> Path:
    real = shutil.which("kubectl")
    assert real, "kubectl is needed to render the manifests"
    stand_in(project, "kubectl", KUBECTL.replace("REAL_KUBECTL", real))
    (project / "bin/maps.py").write_text(MAPS)
    stand_in(project, "dig", DIG)
    stand_in(project, "sleep", "")
    write_env(project / ".env.roam", ROAM_ENV)
    (project / APP_KEY_FILE).write_text("key")
    return project


def recorded(project: Path, name: str) -> str:
    path = project / "bin" / name
    return path.read_text() if path.exists() else ""
