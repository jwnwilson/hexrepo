"""What the agents may do on the cluster. They run code they wrote themselves,
so a permission too many here is a way to take over the cluster."""

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ACCESS = Path(__file__).resolve().parents[2] / "raspberry_kube/infra/agent-access"
WORK = "agent-work"  # The one namespace that OpenHands' agent may change
Manifest = dict[str, Any]


def render(folder: Path) -> list[Manifest]:
    rendered = subprocess.run(
        ["kubectl", "kustomize", str(folder)],
        capture_output=True,
        text=True,
        check=True,
    )
    return list(yaml.safe_load_all(rendered.stdout))


@pytest.fixture(scope="module")
def access() -> list[Manifest]:
    return render(ACCESS)


@pytest.fixture(scope="module")
def limits() -> list[Manifest]:
    return render(ACCESS / "limits")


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
    # the limits. A volume claim's size isn't enforced. An ingress could take over another app's address. A daemon set
    # would run on every node.
    assert writable == {
        "pods",
        "pods/attach",
        "pods/exec",
        "pods/portforward",
        "services",
        "configmaps",
        "secrets",
        "deployments",
        "deployments/scale",
        "statefulsets",
        "statefulsets/scale",
        "replicasets",
        "jobs",
        "cronjobs",
    }
    assert not any("*" in rule["verbs"] for rule in role["rules"])


def test_the_agents_pods_cannot_reach_the_home_network(limits: list[Manifest]) -> None:
    (policy,) = of_kind(limits, "NetworkPolicy")

    assert policy["metadata"]["namespace"] == WORK
    assert policy["spec"]["podSelector"] == {}
    assert set(policy["spec"]["policyTypes"]) == {"Ingress", "Egress"}
    assert policy["spec"]["ingress"] == [{"from": [{"podSelector": {}}]}]
    own_pods, dns, internet = policy["spec"]["egress"]
    assert own_pods == {"to": [{"podSelector": {}}]}
    assert {port["port"] for port in dns["ports"]} == {53}
    assert internet == {
        "to": [
            {
                "ipBlock": {
                    "cidr": "0.0.0.0/0",
                    "except": [
                        "10.0.0.0/8",
                        "100.64.0.0/10",
                        "169.254.0.0/16",
                        "172.16.0.0/12",
                        "192.168.0.0/16",
                    ],
                }
            }
        ]
    }


def test_the_agents_namespace_is_limited(limits: list[Manifest]) -> None:
    (namespace,) = of_kind(limits, "Namespace")
    (quota,) = of_kind(limits, "ResourceQuota")
    hard = quota["spec"]["hard"]

    labels = namespace["metadata"]["labels"]
    assert labels["pod-security.kubernetes.io/enforce"] == "baseline"
    # The nodes these pods share with other apps have 8 GB
    assert (hard["pods"], hard["limits.memory"], hard["requests.memory"]) == (
        "20",
        "8Gi",
        "4Gi",
    )
    # A stateful set could ask for one even though the agent can't
    assert hard["persistentvolumeclaims"] == "0"


def test_the_cluster_enforces_the_rules_for_pods(limits: list[Manifest]) -> None:
    """The rules themselves need a cluster: `make agent-access-verify` tries them."""
    policies = of_kind(limits, "ValidatingAdmissionPolicy")
    bindings = of_kind(limits, "ValidatingAdmissionPolicyBinding")
    checked = {
        (operation, resource)
        for policy in policies
        for rule in policy["spec"]["matchConstraints"]["resourceRules"]
        for operation in rule["operations"]
        for resource in rule["resources"]
    }

    # An update could swap a pod's guard for another image. A forced delete ends the
    # network block before the pod
    assert checked == {
        ("CREATE", "pods"),
        ("UPDATE", "pods"),
        ("DELETE", "pods"),
        ("CREATE", "services"),
        ("UPDATE", "services"),
    }
    assert {policy["spec"]["failurePolicy"] for policy in policies} == {"Fail"}
    assert {b["spec"]["policyName"] for b in bindings} == {
        policy["metadata"]["name"] for policy in policies
    }
    for binding in bindings:
        assert binding["spec"]["validationActions"] == ["Deny"]
        selector = binding["spec"]["matchResources"]["namespaceSelector"]
        assert selector == {"matchLabels": {"kubernetes.io/metadata.name": WORK}}


def test_the_example_has_the_guard_that_the_cluster_requires(
    limits: list[Manifest],
) -> None:
    rules = " ".join(
        rule["expression"]
        for policy in of_kind(limits, "ValidatingAdmissionPolicy")
        for rule in policy["spec"]["validations"]
    )
    deployment, _ = yaml.safe_load_all((ACCESS / "example.yaml").read_text())
    (guard,) = deployment["spec"]["template"]["spec"]["initContainers"]

    assert f"'{guard['image']}'" in rules
    assert f"'{guard['command'][-1]}'" in rules


def test_the_off_switch_finds_everything(access: list[Manifest]) -> None:
    assert all(m["metadata"]["labels"]["agent-access"] == "true" for m in access)


@pytest.mark.parametrize(
    ("answer", "applied"),
    [("no", []), ("", []), ("yes", ["limits", "agent-access"])],
)
def test_the_on_switch_asks_first_and_starts_with_the_limits(
    tmp_path: Path, answer: str, applied: list[str]
) -> None:
    kubectl = tmp_path / "kubectl"
    kubectl.write_text(
        f'#!/bin/bash\necho "$*" >> {tmp_path}/calls\necho "kind: Role"\n'
    )
    kubectl.chmod(0o755)

    subprocess.run(
        ["/bin/bash", str(ACCESS.parents[1] / "scripts/agent-access-on.sh")],
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        input=f"{answer}\n",
        text=True,
        capture_output=True,
        check=False,
    )

    calls = (tmp_path / "calls").read_text().splitlines()
    assert [c.split("/")[-1] for c in calls if c.startswith("apply")] == applied
