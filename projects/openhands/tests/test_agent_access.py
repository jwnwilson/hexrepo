"""What the agents may do on the cluster. They run code they wrote themselves,
so a permission too many here is a way to take over the cluster."""

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ACCESS = Path(__file__).resolve().parents[2] / "raspberry_kube/infra/agent-access"
Manifest = dict[str, Any]


@pytest.fixture(scope="module")
def access() -> list[Manifest]:
    rendered = subprocess.run(
        ["kubectl", "kustomize", str(ACCESS)],
        capture_output=True,
        text=True,
        check=True,
    )
    return list(yaml.safe_load_all(rendered.stdout))


def of_kind(access: list[Manifest], kind: str) -> list[Manifest]:
    return [m for m in access if m["kind"] == kind]


def test_agents_only_read(access: list[Manifest]) -> None:
    (role,) = of_kind(access, "ClusterRole")
    bindings = of_kind(access, "RoleBinding")

    # Kubernetes' own "view" leaves out secrets. "edit" and "admin" don't
    assert {b["roleRef"]["name"] for b in bindings} == {"view"}
    for rule in role["rules"]:
        assert set(rule["verbs"]) <= {"get", "list", "watch"}
        # A subresource like nodes/proxy can run commands with only "get"
        assert not any("/" in name or "*" in name for name in rule["resources"])
        assert "secrets" not in rule["resources"]


def test_only_harmless_things_are_readable_everywhere(access: list[Manifest]) -> None:
    (role,) = of_kind(access, "ClusterRole")
    (binding,) = of_kind(access, "ClusterRoleBinding")

    # Any other role here would also reach pi-roam and Rancher
    assert binding["roleRef"]["name"] == role["metadata"]["name"]
    assert {name for rule in role["rules"] for name in rule["resources"]} == {
        "nodes",
        "namespaces",
        "persistentvolumes",
        "storageclasses",
        "ingressclasses",
    }


def test_private_namespaces_stay_closed(access: list[Manifest]) -> None:
    opened = {b["metadata"]["namespace"] for b in of_kind(access, "RoleBinding")}

    assert "default" in opened
    # Its logs can hold a link that signs in as the owner
    assert "pi-roam" not in opened
    assert not any(name.startswith(("cattle", "fleet")) for name in opened)


def test_the_off_switch_finds_everything(access: list[Manifest]) -> None:
    assert all(m["metadata"]["labels"]["agent-access"] == "true" for m in access)
