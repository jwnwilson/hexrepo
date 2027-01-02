"""The agent must stay contained, and only the login and the webhooks' filter may
reach Pi Roam."""

import re
from pathlib import Path

import pytest
import yaml
from rendered import (
    BLOCKED,
    Manifest,
    container,
    containers,
    find,
    mounts,
    pod_specs,
    readers,
)

PROJECT = Path(__file__).resolve().parents[1]
OPENHANDS_LOGIN = PROJECT.parent / "openhands/infra/k3s/app/login.yaml"


def test_finds_a_secret_whatever_the_order_of_its_fields() -> None:
    reference = {"key": "github-app.pem", "name": "github-app-key"}
    item = {"name": "agent", "env": [{"valueFrom": {"secretKeyRef": reference}}]}

    assert readers({"containers": [item], "volumes": []}, "github-app-key") == {"agent"}


@pytest.fixture(scope="module")
def roam(manifests: list[Manifest]) -> Manifest:
    pod: Manifest = find(manifests, "StatefulSet", "roam")["spec"]["template"]["spec"]
    return pod


def test_only_docker_is_privileged_and_only_in_a_user_namespace(
    manifests: list[Manifest], roam: Manifest
) -> None:
    for pod in pod_specs(manifests):
        names = {c["name"] for c in containers(pod)}
        privileged = {
            c["name"] for c in containers(pod) if c["securityContext"].get("privileged")
        }
        # Without it, Docker doesn't start
        assert privileged == names & {"docker"}
        assert not privileged or pod["hostUsers"] is False
    assert container(roam, "docker")
    assert roam["hostUsers"] is False


def test_every_other_container_is_locked_down(manifests: list[Manifest]) -> None:
    for pod in pod_specs(manifests):
        for item in containers(pod):
            if item["name"] == "docker":
                continue
            context = item["securityContext"]
            assert context["allowPrivilegeEscalation"] is False, item["name"]
            assert context["capabilities"] == {"drop": ["ALL"]}, item["name"]
            assert context["readOnlyRootFilesystem"] is True, item["name"]
            assert context["seccompProfile"] == {"type": "RuntimeDefault"}, item["name"]


def test_nothing_runs_as_root(manifests: list[Manifest]) -> None:
    for pod in pod_specs(manifests):
        for item in containers(pod):
            assert item["securityContext"]["runAsUser"] >= 1000, item["name"]


def test_pods_get_nothing_from_the_host(
    manifests: list[Manifest],
) -> None:
    for pod in pod_specs(manifests):
        assert not {"hostNetwork", "hostPID", "hostIPC"} & set(pod)
        assert not any("hostPath" in volume for volume in pod["volumes"])


def test_only_the_agent_gets_the_kubernetes_login(
    manifests: list[Manifest], roam: Manifest
) -> None:
    for pod in pod_specs(manifests):
        assert pod["automountServiceAccountToken"] is False
        logins = {v["name"] for v in pod["volumes"] if "projected" in v}
        holders = {
            c["name"]
            for c in containers(pod)
            if logins & {name for name, _ in mounts(c).values()}
        }
        # test_manager_manifests.py checks what the manager's allows
        assert holders == ({"roam"} if pod == roam else holders & {"manager"})


def test_every_container_has_limits(manifests: list[Manifest]) -> None:
    for pod in pod_specs(manifests):
        for item in containers(pod):
            assert {"cpu", "memory"} <= set(item["resources"]["limits"]), item["name"]


def test_guard_runs_first(roam: Manifest) -> None:
    guard = roam["initContainers"][0]
    script = guard["command"][-1]

    assert guard["name"] == "guard"
    assert '! nc -z -w 2 "$NODE_ADDRESS" 22' in script
    assert '! nc -z -w 2 "$NODE_ADDRESS" 10250' in script


def test_pi_roam_keeps_the_images_init(roam: Manifest) -> None:
    # `command` would replace the image's entry point, which `args` keeps
    item = container(roam, "roam")

    assert "command" not in item
    assert item["args"][:2] == ["pi-roam", "server"]


def test_only_the_installer_sees_the_saved_kubectl(roam: Manifest) -> None:
    """Or the agent could change what the next pod runs."""
    readers = {
        c["name"]
        for c in containers(roam)
        for name, folder in mounts(c).values()
        if name == "state" and folder in {None, "kubectl"}
    }

    assert readers == {"kubectl"}


def test_docker_opens_no_network_port(roam: Manifest) -> None:
    args = container(roam, "docker")["args"]

    # Without this first word, the image adds an open TCP port of its own
    assert args[0] == "dockerd"
    assert not any("tcp://" in arg for arg in args)


def test_docker_sees_the_projects_but_not_pi_roams_data(roam: Manifest) -> None:
    agent = mounts(container(roam, "roam"))
    docker = mounts(container(roam, "docker"))

    assert docker["/home/pi/projects"] == agent["/home/pi/projects"]
    assert agent["/home/pi"] not in docker.values()


def test_each_secret_reaches_one_container(roam: Manifest) -> None:
    assert readers(roam, "roam") == {"roam"}
    assert readers(roam, "github-app") == {"github-token"}
    assert readers(roam, "github-app-key") == {"github-token"}
    assert readers(roam, "login") == readers(roam, "login-emails") == set()


def test_only_pi_roam_reads_the_notion_settings(roam: Manifest) -> None:
    assert readers(roam, "roam-notion") == {"roam"}
    # As files, so the agent's commands don't all inherit the token
    assert "/etc/roam-notion" in mounts(container(roam, "roam"))
    volume = next(v for v in roam["volumes"] if v["name"] == "notion")
    assert volume["secret"]["optional"] is True


def test_agent_can_read_but_not_replace_its_github_token(roam: Manifest) -> None:
    mount = next(
        m
        for m in container(roam, "roam")["volumeMounts"]
        if m["mountPath"] == "/run/harness"
    )
    assert mount["readOnly"] is True


def test_probes_use_the_public_name(roam: Manifest) -> None:
    # From outside the pod, Pi Roam refuses every other name, localhost included
    item = container(roam, "roam")
    host = item["args"][item["args"].index("--public-host") + 1]
    for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
        request = item[probe]["httpGet"]
        assert request["path"] == "/healthz"
        assert request["httpHeaders"] == [{"name": "Host", "value": host}]


def test_public_name_matches_the_ingress(
    manifests: list[Manifest], roam: Manifest
) -> None:
    args = container(roam, "roam")["args"]
    spec = find(manifests, "Ingress", "pi-roam")["spec"]
    host = args[args.index("--public-host") + 1]

    assert [rule["host"] for rule in spec["rules"]] == [host]
    assert spec["tls"][0]["hosts"] == [host]


def test_everything_is_blocked_unless_allowed(manifests: list[Manifest]) -> None:
    policy = find(manifests, "NetworkPolicy", "deny-by-default")["spec"]

    assert policy == {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]}


def test_only_the_login_and_the_webhooks_filter_can_reach_pi_roam(
    manifests: list[Manifest],
) -> None:
    policy = find(manifests, "NetworkPolicy", "roam")["spec"]

    assert policy["podSelector"] == {"matchLabels": {"app": "roam"}}
    assert policy["ingress"] == [
        {
            "from": [
                {"podSelector": {"matchLabels": {"app": "login"}}},
                {"podSelector": {"matchLabels": {"app": "hooks"}}},
            ],
            "ports": [{"port": 8799, "protocol": "TCP"}],
        }
    ]


def test_agent_only_reaches_kubernetes_and_approvals_on_private_networks(
    manifests: list[Manifest],
) -> None:
    policy = find(manifests, "NetworkPolicy", "roam")["spec"]
    # test_sandbox_manifests.py and test_manager_manifests.py check the last two
    dns, internet, kubernetes, approvals, whisper, _, _ = policy["egress"]

    assert {port["port"] for port in dns["ports"]} == {53}
    (destination,) = internet["to"]
    assert destination["ipBlock"]["cidr"] == "0.0.0.0/0"
    assert set(destination["ipBlock"]["except"]) == BLOCKED
    (api,) = kubernetes["to"]
    assert api == {"ipBlock": {"cidr": "KUBERNETES_API/32"}}
    assert kubernetes["ports"] == [{"port": 6443, "protocol": "TCP"}]
    (approver,) = approvals["to"]
    assert approver == {
        "namespaceSelector": {
            "matchLabels": {"kubernetes.io/metadata.name": "openhands"}
        },
        "podSelector": {"matchLabels": {"app": "board"}},
    }
    assert approvals["ports"] == [{"port": 8011, "protocol": "TCP"}]
    assert whisper == {
        "to": [{"podSelector": {"matchLabels": {"app": "whisper"}}}],
        "ports": [{"port": 10300, "protocol": "TCP"}],
    }


def test_only_pi_roam_reaches_whisper_which_reaches_nothing(
    manifests: list[Manifest],
) -> None:
    policy = find(manifests, "NetworkPolicy", "whisper")["spec"]

    assert policy == {
        "podSelector": {"matchLabels": {"app": "whisper"}},
        "policyTypes": ["Ingress", "Egress"],
        "ingress": [
            {
                "from": [{"podSelector": {"matchLabels": {"app": "roam"}}}],
                "ports": [{"port": 10300, "protocol": "TCP"}],
            }
        ],
    }


def test_whisper_keeps_what_was_said_to_itself(manifests: list[Manifest]) -> None:
    pod = find(manifests, "Deployment", "whisper")["spec"]["template"]["spec"]
    args = container(pod, "whisper")["args"]
    volumes = {volume["name"]: volume for volume in pod["volumes"]}

    # It logs every transcript, so the log leaves out the message
    assert "message" not in args[args.index("--log-format") + 1]
    assert "--debug" not in args
    # Recordings never reach the disk
    assert volumes["tmp"]["emptyDir"]["medium"] == "Memory"
    assert not any("secret" in volume for volume in volumes.values())


def test_dictation_uses_our_whisper(roam: Manifest) -> None:
    env = {i["name"]: i.get("value") for i in container(roam, "roam")["env"]}

    assert env["PI_ROAM_WHISPER_URI"] == "tcp://whisper:10300"
    assert env["PI_ROAM_WHISPER_LANGUAGE"] == "en"


def test_certificate_checks_are_allowed(manifests: list[Manifest]) -> None:
    policy = find(manifests, "NetworkPolicy", "certificate-checks")["spec"]

    assert policy["podSelector"] == {
        "matchLabels": {"acme.cert-manager.io/http01-solver": "true"}
    }
    assert policy["ingress"][0]["ports"] == [{"port": 8089, "protocol": "TCP"}]


def test_visitors_only_reach_the_login_and_the_webhooks_filter(
    manifests: list[Manifest],
) -> None:
    services = {
        path["backend"]["service"]["name"]
        for ingress in manifests
        if ingress["kind"] == "Ingress"
        for rule in ingress["spec"]["rules"]
        for path in rule["http"]["paths"]
    }

    # test_previews.py checks that a preview's service is its login, and test_hooks.py
    # what the filter lets through
    previews = {f"preview-{number}" for number in range(1, 6)}
    assert services == {"login", "hooks"} | previews
    assert not [
        m
        for m in manifests
        if m["kind"] == "Service" and m["spec"].get("type", "ClusterIP") != "ClusterIP"
    ]


def test_login_matches_the_openhands_one(manifests: list[Manifest]) -> None:
    openhands = next(
        m
        for m in yaml.safe_load_all(OPENHANDS_LOGIN.read_text())
        if m["kind"] == "Deployment"
    )["spec"]["template"]["spec"]
    expected = {
        item["name"]: item["value"] for item in openhands["containers"][0]["env"]
    } | {"OAUTH2_PROXY_UPSTREAMS": "http://roam:8799"}
    pod = find(manifests, "Deployment", "login")["spec"]["template"]["spec"]
    env = {i["name"]: i["value"] for i in container(pod, "oauth2-proxy")["env"]}

    # Pi Roam's page takes a 401 as "signed out" and forgets the browser, so
    # the proxy must never send one of its own
    assert expected.pop("OAUTH2_PROXY_API_ROUTES")
    assert env == expected


def test_a_deploy_shows_our_page_instead_of_a_502(manifests: list[Manifest]) -> None:
    pod = find(manifests, "Deployment", "login")["spec"]["template"]["spec"]
    login = container(pod, "oauth2-proxy")
    env = {i["name"]: i["value"] for i in login["env"]}
    volume, _ = mounts(login)[env["OAUTH2_PROXY_CUSTOM_TEMPLATES_DIR"]]
    source = next(v for v in pod["volumes"] if v["name"] == volume)["configMap"]

    # The login looks for this file, and quietly uses its own page without it
    assert set(find(manifests, "ConfigMap", source["name"])["data"]) == {"error.html"}


def test_what_visitors_reach_finishes_its_requests_before_it_stops(
    manifests: list[Manifest],
) -> None:
    previews = [f"preview-{number}" for number in range(1, 6)]
    for name in ("login", "hooks", *previews):
        pod = find(manifests, "Deployment", name)["spec"]["template"]["spec"]
        for item in containers(pod):
            # Done by Kubernetes, because the login's image has no `sleep`
            assert item["lifecycle"] == {"preStop": {"sleep": {"seconds": 5}}}


def test_only_the_login_says_who_you_are(manifests: list[Manifest]) -> None:
    """Pi Roam signs in whoever X-Forwarded-Email names. By default the login
    sets it, and removes one that a browser sent."""
    pod = find(manifests, "Deployment", "login")["spec"]["template"]["spec"]
    names = {i["name"] for i in container(pod, "oauth2-proxy")["env"]}

    assert not names & {
        "OAUTH2_PROXY_PASS_USER_HEADERS",
        "OAUTH2_PROXY_SKIP_AUTH_STRIP_HEADERS",
        "OAUTH2_PROXY_SKIP_AUTH_ROUTES",
        "OAUTH2_PROXY_SKIP_AUTH_REGEX",
        "OAUTH2_PROXY_SKIP_AUTH_PREFLIGHT",
        "OAUTH2_PROXY_TRUSTED_IPS",
    }


def test_images_are_pinned(manifests: list[Manifest]) -> None:
    for pod in pod_specs(manifests):
        for item in containers(pod):
            # The deploy fills in ours, and tests/test_scripts.py checks that
            pinned = r"\S+:[\w.-]+@(sha256:[0-9a-f]{64}|(SANDBOX_)?IMAGE_DIGEST)"
            assert re.fullmatch(pinned, item["image"]), item["name"]


def test_everything_is_in_one_namespace(manifests: list[Manifest]) -> None:
    namespaces = {
        m["metadata"].get("namespace") for m in manifests if m["kind"] != "Namespace"
    }
    assert namespaces == {"pi-roam"}


def test_dns_leaves_openhands_records_alone() -> None:
    """Its Terraform is linked from OpenHands, whose sandboxes have records too."""
    files = sorted((PROJECT / "infra/tf").glob("*.tf"))
    code = "".join(path.read_text() for path in files)

    assert re.findall(r'^resource "(\S+)" "(\S+)"', code, re.MULTILINE) == [
        ("aws_route53_record", "ui"),
        ("aws_route53_record", "preview"),
    ]
