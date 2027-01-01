"""The sandbox manager may change the sandboxes, and nothing else here."""

from rendered import Manifest, container, find, mounts

NAME = "sandbox-manager"


def test_it_may_touch_only_the_sandboxes(manifests: list[Manifest]) -> None:
    rules = find(manifests, "Role", NAME)["rules"]
    names = [f"sandbox-{index}" for index in range(5)]

    assert [
        (
            rule["apiGroups"],
            rule["resources"],
            rule.get("resourceNames"),
            rule["verbs"],
        )
        for rule in rules
    ] == [
        (["apps"], ["statefulsets"], ["sandbox"], ["get", "patch"]),
        ([""], ["configmaps"], ["sandbox-settings"], ["get", "patch"]),
        ([""], ["pods"], names, ["get", "delete"]),
        (["metrics.k8s.io"], ["pods"], names, ["get"]),
    ]


def test_only_it_has_that_role(manifests: list[Manifest]) -> None:
    bindings = [m for m in manifests if m["kind"].endswith("RoleBinding")]
    account = {"kind": "ServiceAccount", "name": NAME, "namespace": "pi-roam"}

    assert [one["subjects"] for one in bindings] == [[account]]
    users = {
        m["metadata"]["name"]
        for m in manifests
        if m["kind"] in {"StatefulSet", "Deployment"}
        and m["spec"]["template"]["spec"].get("serviceAccountName") == NAME
    }
    assert users == {NAME}


def test_only_pi_roam_reaches_it(manifests: list[Manifest]) -> None:
    policy = find(manifests, "NetworkPolicy", NAME)["spec"]
    theirs = find(manifests, "NetworkPolicy", "roam")["spec"]["egress"]
    port = [{"port": 8012, "protocol": "TCP"}]

    assert policy["policyTypes"] == ["Ingress", "Egress"]
    assert policy["ingress"] == [
        {"from": [{"podSelector": {"matchLabels": {"app": "roam"}}}], "ports": port}
    ]
    # DNS, and the Kubernetes API
    assert policy["egress"] == [theirs[0], theirs[2]]
    assert theirs[-1] == {
        "to": [{"podSelector": {"matchLabels": {"app": NAME}}}],
        "ports": port,
    }


def test_it_holds_nothing_else(manifests: list[Manifest]) -> None:
    pod = find(manifests, "Deployment", NAME)["spec"]["template"]["spec"]

    assert [volume["name"] for volume in pod["volumes"]] == ["kubernetes-login"]
    assert set(mounts(container(pod, "manager"))) == {
        "/var/run/secrets/kubernetes.io/serviceaccount"
    }
