"""make cluster-verify must notice each way that a rebuilt cluster can be wrong."""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "raspberry_kube/scripts/check-cluster.sh"
TUNNEL = "203.0.113.7"
PUBLIC = "8.8.4.4"  # Never asked: curl and dig are stand-ins
INVENTORY = """
cluster:
  vars: {ansible_become_password: "{{ lookup('pipe', 'exit 1') }}"}
  children:
    control_plane:
      hosts:
        master:
          node_taints: ["node-role.kubernetes.io/control-plane:NoSchedule"]
    workers:
      hosts:
        plain: {}
        models:
          node_labels: [dedicated=inference, node-type=llm-api]
          node_taints: ["dedicated=inference:NoSchedule"]
"""
KUBECTL = """#!/bin/bash
[[ -z ${OFFLINE:-} ]] || exit 1
case "$*" in
  "config view"*) echo https://cluster.example ;;
  "get nodes"*) cat "$DATA/nodes.json" ;;
  "get deployments"*) cat "$DATA/workloads.json" ;;
  "get certificates"*) cat "$DATA/certificates.json" ;;
  *deployment*frpc*) echo "${CONNECTED-1}" ;;
  *frp-server*) echo 203.0.113.7 ;;
  *) echo "unexpected: $*" >&2; exit 1 ;;
esac
"""
# Answers as the site and the DNS record named in $BROKEN would not
CURL = """#!/bin/bash
[[ "$*" == *"--resolve "*":443:203.0.113.7"* ]] || exit 9
[[ -n ${BROKEN:-} && "$*" == *"$BROKEN"* ]] && { echo "$ANSWER"; exit "${CODE:-0}"; }
echo 403
"""
DIG = """#!/bin/bash
[[ -n ${MOVED:-} && "$*" == *"$MOVED"* ]] && { echo 203.0.113.99; exit; }
[[ -n ${EXTRA:-} && "$*" == *"$EXTRA"* ]] && echo 203.0.113.99
[[ -n ${NO_DNS:-} && "$*" == *"$NO_DNS"* ]] && exit 9
echo 203.0.113.7
"""


def node(name: str, taint: dict[str, str] | None = None, **labels: str) -> Any:
    return {
        "metadata": {"name": name, "labels": labels},
        "spec": {"taints": [taint] if taint else []},
        "status": {"conditions": [{"type": "Ready", "status": "True"}]},
    }


def healthy() -> dict[str, list[Any]]:
    apps = re.findall(r"^  ([a-z-]+/[a-z-]+)$", SCRIPT.read_text(), re.MULTILINE)
    assert apps, "the script lists what must run"
    return {
        "nodes": [
            node(
                "master",
                {
                    "key": "node-role.kubernetes.io/control-plane",
                    "effect": "NoSchedule",
                },
            ),
            node("plain"),
            node(
                "models",
                {"key": "dedicated", "value": "inference", "effect": "NoSchedule"},
                **{"dedicated": "inference", "node-type": "llm-api"},
            ),
        ],
        "workloads": [
            {
                "kind": "Deployment",
                "metadata": dict(zip(("namespace", "name"), app.split("/"))),
                "spec": {"replicas": 1},
                "status": {"readyReplicas": 1},
            }
            for app in apps
        ],
        "certificates": [
            {
                "metadata": {"namespace": "default", "name": "site"},
                "status": {"conditions": [{"type": "Ready", "status": "True"}]},
            }
        ],
    }


def verify(
    folder: Path, cluster: dict[str, list[Any]], address: str = TUNNEL, **env: str
) -> tuple[int, str]:
    for name, items in cluster.items():
        (folder / f"{name}.json").write_text(json.dumps({"items": items}))
    for name, body in {"kubectl": KUBECTL, "curl": CURL, "dig": DIG}.items():
        (folder / name).write_text(body.replace(TUNNEL, address))
        (folder / name).chmod(0o755)
    (folder / "inventory.yaml").write_text(INVENTORY)
    result = subprocess.run(
        [SCRIPT],
        env=os.environ
        | {"DATA": str(folder), "INVENTORY": str(folder / "inventory.yaml")}
        | env
        | {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr


def test_a_complete_cluster_passes(tmp_path: Path) -> None:
    code, output = verify(tmp_path, healthy())

    assert code == 0, output
    assert "FAIL" not in output
    for site in (
        "rancher",
        "agents",
        "sandbox-3",
        "roam",
        "sandbox-pi-5",
        "llm-api",
        "temporal",
    ):
        assert f"{site}.jwnwilson.co.uk" in output


def without(cluster: dict[str, list[Any]], kind: str, name: str) -> dict[str, Any]:
    kept = [item for item in cluster[kind] if item["metadata"]["name"] != name]
    assert len(kept) < len(cluster[kind])
    return cluster | {kind: kept}


def replaced(cluster: dict[str, list[Any]], kind: str, new: Any) -> dict[str, Any]:
    name = new["metadata"]["name"]
    return cluster | {kind: [*without(cluster, kind, name)[kind], new]}


NOT_READY = {"conditions": [{"type": "Ready", "status": "False"}]}


@pytest.mark.parametrize(
    ("cluster", "problem"),
    [
        (without(healthy(), "nodes", "plain"), "plain"),
        (replaced(healthy(), "nodes", node("plain") | {"status": NOT_READY}), "plain"),
        (replaced(healthy(), "nodes", node("plain") | {"status": {}}), "plain"),
        (replaced(healthy(), "nodes", node("models")), "models"),
        (healthy() | {"nodes": [*healthy()["nodes"], {}]}, "could not be checked"),
        (without(healthy(), "workloads", "roam"), "pi-roam/roam"),
        (
            replaced(
                healthy(),
                "workloads",
                {
                    "kind": "StatefulSet",
                    "metadata": {"namespace": "pi-roam", "name": "roam"},
                    "spec": {"replicas": 1},
                    "status": {},
                },
            ),
            "pi-roam/roam",
        ),
        (
            replaced(
                healthy(),
                "workloads",
                {
                    "kind": "Deployment",
                    "metadata": {"namespace": "default", "name": "temporal"},
                    "spec": {"replicas": 0},
                    "status": {},
                },
            ),
            "default/temporal",
        ),
        (
            replaced(
                healthy(),
                "certificates",
                {
                    "metadata": {"namespace": "default", "name": "site"},
                    "status": NOT_READY,
                },
            ),
            "default/site",
        ),
        (healthy() | {"certificates": []}, "certificates"),
    ],
    ids=[
        "node missing",
        "node not ready",
        "node says nothing",
        "labels and taints missing",
        "unreadable answer",
        "app missing",
        "app not ready",
        "app paused",
        "certificate not ready",
        "no certificates",
    ],
)
def test_finds_what_is_wrong_in_the_cluster(
    tmp_path: Path, cluster: dict[str, list[Any]], problem: str
) -> None:
    code, output = verify(tmp_path, cluster)

    assert code == 1
    failures = [line for line in output.splitlines() if line.startswith("FAIL")]
    assert len(failures) == 1, output
    assert problem in failures[0]


@pytest.mark.parametrize(
    "env",
    [
        {"BROKEN": "roam.", "ANSWER": "502"},
        {"BROKEN": "roam.", "ANSWER": "000", "CODE": "60"},
        {"BROKEN": "roam.", "ANSWER": "200", "CODE": "28"},
        {"MOVED": "roam."},
        {"EXTRA": "roam."},
        {"NO_DNS": "roam."},
    ],
    ids=[
        "error page",
        "bad certificate",
        "stops halfway",
        "DNS points elsewhere",
        "DNS also points elsewhere",
        "DNS doesn't answer",
    ],
)
def test_finds_a_site_that_visitors_cant_reach(
    tmp_path: Path, env: dict[str, str]
) -> None:
    code, output = verify(tmp_path, healthy(), **env)

    assert code == 1
    failures = [line for line in output.splitlines() if line.startswith("FAIL")]
    assert len(failures) == 1, output
    assert "roam.jwnwilson.co.uk" in failures[0]
    assert "temporal.jwnwilson.co.uk" in output, "the other sites are still checked"


def test_a_disconnected_tunnel_is_a_failure(tmp_path: Path) -> None:
    code, output = verify(tmp_path, healthy(), CONNECTED="")

    assert code == 1
    assert "FAIL  the cluster has a public address" in output


def test_another_target_needs_only_its_own_apps(tmp_path: Path) -> None:
    cluster = healthy()
    own = ("traefik", "cert-manager", "cattle-system", "pi-roam")
    cluster["workloads"] = [
        app for app in cluster["workloads"] if app["metadata"]["namespace"] in own
    ]
    example = SCRIPT.parents[1] / "targets/example"
    target = tmp_path / "acme"
    target.mkdir()
    settings = (example / "target.env").read_text()
    (target / "target.env").write_text(f"{settings}ADDRESS=203.0.113.7\n")
    (target / "inventory.yaml").write_text(INVENTORY)

    code, output = verify(tmp_path, cluster, TARGET=str(target))

    # 203.0.113.0/24 is for examples, and DNS can never point there
    assert "isn't a public one" in output
    (target / "target.env").write_text(f"{settings}ADDRESS={PUBLIC}\n")
    code, output = verify(tmp_path, cluster, PUBLIC, TARGET=str(target))

    assert code == 0, output
    assert "roam.agents-1.example.org answers, with a test certificate" in output
    assert "jwnwilson" not in output


def test_no_answer_from_the_cluster_never_passes(tmp_path: Path) -> None:
    code, output = verify(tmp_path, healthy(), OFFLINE="yes")

    assert code != 0
    assert "ok " not in output
