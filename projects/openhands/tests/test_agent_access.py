"""What the agents may do on the cluster. They run code they wrote themselves,
so a permission too many here is a way to take over the cluster."""

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ACCESS = Path(__file__).resolve().parents[2] / "raspberry_kube/infra/agent-access"
WORK = "agent-work"  # The one namespace that OpenHands' agent may change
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


def test_agents_only_read_outside_their_own_namespace(access: list[Manifest]) -> None:
    (role,) = of_kind(access, "ClusterRole")
    bindings = [
        b for b in of_kind(access, "RoleBinding") if b["roleRef"]["kind"] != "Role"
    ]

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


def test_only_openhands_manages_the_agents_namespace(access: list[Manifest]) -> None:
    (binding,) = [
        b for b in of_kind(access, "RoleBinding") if b["roleRef"]["kind"] == "Role"
    ]
    (role,) = of_kind(access, "Role")

    assert binding["metadata"]["namespace"] == role["metadata"]["namespace"] == WORK
    assert binding["subjects"] == [
        {"kind": "ServiceAccount", "name": "agent", "namespace": "openhands"}
    ]


def test_the_agent_cannot_lift_its_own_limits(access: list[Manifest]) -> None:
    (role,) = of_kind(access, "Role")
    writable = {
        name
        for rule in role["rules"]
        if set(rule["verbs"]) - {"get", "list", "watch"}
        for name in rule["resources"]
    }

    # Left out on purpose: network policies, quotas, roles and service accounts are
    # the limits. An ingress could take over another app's address. A daemon set
    # would run on every node.
    assert writable == {
        "pods",
        "pods/attach",
        "pods/exec",
        "pods/portforward",
        "services",
        "configmaps",
        "secrets",
        "persistentvolumeclaims",
        "deployments",
        "deployments/scale",
        "statefulsets",
        "statefulsets/scale",
        "replicasets",
        "jobs",
        "cronjobs",
    }
    assert not any("*" in rule["verbs"] for rule in role["rules"])


def test_the_agents_pods_cannot_reach_the_home_network(access: list[Manifest]) -> None:
    (policy,) = of_kind(access, "NetworkPolicy")

    assert policy["metadata"]["namespace"] == WORK
    assert policy["spec"]["podSelector"] == {}
    assert set(policy["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    assert policy["spec"]["ingress"] == [{"from": [{"podSelector": {}}]}]
    (internet,) = [
        to["ipBlock"]
        for rule in policy["spec"]["egress"]
        for to in rule["to"]
        if "ipBlock" in to
    ]
    assert {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"} <= set(internet["except"])


def test_the_agents_namespace_is_limited(access: list[Manifest]) -> None:
    (namespace,) = of_kind(access, "Namespace")
    (quota,) = of_kind(access, "ResourceQuota")
    (binding,) = of_kind(access, "ValidatingAdmissionPolicyBinding")

    labels = namespace["metadata"]["labels"]
    assert labels["pod-security.kubernetes.io/enforce"] == "baseline"
    assert {"pods", "limits.cpu", "limits.memory"} <= set(quota["spec"]["hard"])
    # Without this, the rules would exist but refuse nothing
    assert binding["spec"]["validationActions"] == ["Deny"]
    selector = binding["spec"]["matchResources"]["namespaceSelector"]
    assert selector["matchLabels"] == {"kubernetes.io/metadata.name": WORK}


def test_the_off_switch_finds_everything(access: list[Manifest]) -> None:
    assert all(m["metadata"]["labels"]["agent-access"] == "true" for m in access)
