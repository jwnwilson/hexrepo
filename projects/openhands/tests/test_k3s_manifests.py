"""The agent must stay contained, and only the login may reach OpenHands."""

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from harness.claude_fork import COPY_COMMAND
from harness.weekly_review import TIME_LIMIT_SECONDS
from harness_helper.interactor.openhands import WORK_FOLDER

PROJECT = Path(__file__).resolve().parents[1]
APP = PROJECT / "infra/k3s/app"
PRIVATE_NETWORKS = {
    "10.0.0.0/8",
    "100.64.0.0/10",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.168.0.0/16",
}
Manifest = dict[str, Any]


@pytest.fixture(scope="module")
def manifests() -> list[Manifest]:
    rendered = subprocess.run(
        ["kubectl", "kustomize", "--load-restrictor", "LoadRestrictionsNone", str(APP)],
        capture_output=True,
        text=True,
        check=True,
    )
    return list(yaml.safe_load_all(rendered.stdout))


def find(manifests: list[Manifest], kind: str, name: str) -> Manifest:
    return next(
        m for m in manifests if m["kind"] == kind and m["metadata"]["name"] == name
    )


def pod_specs(manifests: list[Manifest]) -> list[Manifest]:
    return [
        m["spec"]["template"]["spec"]
        for m in manifests
        if m["kind"] in {"StatefulSet", "Deployment"}
    ]


def containers(pod: Manifest) -> list[Manifest]:
    return [*pod.get("initContainers", []), *pod["containers"]]


@pytest.fixture(scope="module")
def canvas(manifests: list[Manifest]) -> Manifest:
    spec: Manifest = find(manifests, "StatefulSet", "canvas")["spec"]
    pod: Manifest = spec["template"]["spec"]
    return pod


@pytest.fixture(scope="module")
def helper(manifests: list[Manifest]) -> Manifest:
    spec: Manifest = find(manifests, "Deployment", "harness-helper")["spec"]
    pod: Manifest = spec["template"]["spec"]
    return pod


def container(pod: Manifest, name: str) -> Manifest:
    return next(c for c in containers(pod) if c["name"] == name)


def mounts(item: Manifest) -> dict[str, str]:
    return {m["mountPath"]: m["name"] for m in item.get("volumeMounts", [])}


def test_privileged_containers_only_run_in_a_user_namespace(
    manifests: list[Manifest],
) -> None:
    for pod in pod_specs(manifests):
        is_privileged = any(
            c["securityContext"].get("privileged") for c in containers(pod)
        )
        assert not is_privileged or pod["hostUsers"] is False


def test_only_docker_is_privileged(manifests: list[Manifest]) -> None:
    privileged = {
        c["name"]
        for pod in pod_specs(manifests)
        for c in containers(pod)
        if c["securityContext"].get("privileged")
    }
    assert privileged == {"docker"}


def test_every_other_container_is_locked_down(manifests: list[Manifest]) -> None:
    for pod in pod_specs(manifests):
        for item in containers(pod):
            if item["name"] == "docker":
                continue
            context = item["securityContext"]
            assert context["allowPrivilegeEscalation"] is False, item["name"]
            assert context["capabilities"] == {"drop": ["ALL"]}, item["name"]


def test_nothing_runs_as_root(manifests: list[Manifest]) -> None:
    for pod in pod_specs(manifests):
        for item in containers(pod):
            assert item["securityContext"]["runAsUser"] >= 1000, item["name"]


def test_pods_get_nothing_from_the_host(manifests: list[Manifest]) -> None:
    for pod in pod_specs(manifests):
        assert not {"hostNetwork", "hostPID", "hostIPC"} & set(pod)
        assert not any("hostPath" in volume for volume in pod["volumes"])


def test_only_the_agent_gets_the_kubernetes_login(
    manifests: list[Manifest], canvas: Manifest
) -> None:
    for pod in pod_specs(manifests):
        assert pod["automountServiceAccountToken"] is False
        logins = {v["name"] for v in pod["volumes"] if "projected" in v}
        readers = {c["name"] for c in containers(pod) if logins & {*mounts(c).values()}}
        assert readers == ({"canvas"} if pod == canvas else set())


def test_guard_runs_first(canvas: Manifest) -> None:
    guard = canvas["initContainers"][0]

    assert guard["name"] == "guard"
    assert '! nc -z -w 2 "$NODE_ADDRESS" 22' in guard["command"][-1]
    assert '! nc -z -w 2 "$NODE_ADDRESS" 10250' in guard["command"][-1]


def test_only_the_installer_sees_the_saved_kubectl(canvas: Manifest) -> None:
    """Or the agent could change what the next pod runs."""
    readers = {
        c["name"]
        for c in containers(canvas)
        for m in c.get("volumeMounts", [])
        if m["name"] == "state" and m.get("subPath") in {None, "kubectl"}
    }

    assert readers == {"kubectl"}


def test_docker_opens_no_network_port(canvas: Manifest) -> None:
    args = container(canvas, "docker")["args"]

    # Without this first word, the image adds an open TCP port of its own
    assert args[0] == "dockerd"
    assert not any("tcp://" in arg for arg in args)


def test_docker_sees_the_same_files_as_the_agent(canvas: Manifest) -> None:
    state = {
        path: name
        for path, name in mounts(container(canvas, "canvas")).items()
        if name == "state" and not path.endswith("/.claude")
    }

    # Where the image keeps projects. Unmounted, it belongs to root here, and
    # OpenHands refuses to start.
    assert "/projects" in state
    assert WORK_FOLDER in state
    assert len(state) == 3
    assert state.items() <= mounts(container(canvas, "docker")).items()


def test_docker_cannot_read_the_claude_login(canvas: Manifest) -> None:
    assert "/home/openhands/.claude" not in mounts(container(canvas, "docker"))


@pytest.mark.parametrize("name", ["canvas", "helper"])
def test_only_the_token_job_gets_the_app_key(
    name: str, request: pytest.FixtureRequest
) -> None:
    pod = request.getfixturevalue(name)
    key = next(v["name"] for v in pod["volumes"] if v["name"] == "app-key")
    readers = {c["name"] for c in containers(pod) if key in mounts(c).values()}
    settings = {
        c["name"]
        for c in containers(pod)
        for source in c.get("envFrom", [])
        if source["secretRef"]["name"] == "github-app"
    }

    assert readers == settings == {"github-token"}


def test_agent_can_read_but_not_replace_its_github_token(canvas: Manifest) -> None:
    mount = next(
        m
        for m in container(canvas, "canvas")["volumeMounts"]
        if m["mountPath"] == "/run/harness"
    )
    assert mount["readOnly"] is True


def test_agent_does_not_get_the_login_secrets(canvas: Manifest) -> None:
    used = set(re.findall(r"'(?:secretName|name)': '([^']+)'", str(canvas)))

    assert not used & {"login", "login-emails"}


def test_openhands_enforces_its_key(canvas: Manifest) -> None:
    """The image takes the key from LOCAL_BACKEND_API_KEY, but only checks it on
    requests when it is also set under this name."""
    env = {item["name"]: item for item in container(canvas, "canvas")["env"]}

    assert env["OH_SESSION_API_KEYS_0"]["valueFrom"] == {
        "secretKeyRef": {"name": "canvas", "key": "LOCAL_BACKEND_API_KEY"}
    }


def test_page_with_the_key_is_kept_from_the_agents_containers(
    canvas: Manifest,
) -> None:
    """New browsers get the key from the page, so nothing else may load it."""
    allowed = {"name": "AGENT_CANVAS_ALLOW_LAN_SESSION_KEY", "value": "true"}
    assert allowed in container(canvas, "canvas")["env"]

    docker = container(canvas, "docker")
    pod_address = {"fieldRef": {"fieldPath": "status.podIP"}}
    assert {"name": "POD_IP", "valueFrom": pod_address} in docker["env"]
    # Ahead of the real one in the image's PATH
    assert mounts(docker)["/usr/local/sbin/dockerd"] == "docker-start"


def test_everything_is_blocked_unless_allowed(manifests: list[Manifest]) -> None:
    policy = find(manifests, "NetworkPolicy", "deny-by-default")["spec"]

    assert policy == {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]}


def test_only_the_login_and_the_harness_helper_can_reach_openhands(
    manifests: list[Manifest],
) -> None:
    """The helper has OpenHands' key anyway, and no agent runs in its pod."""
    policy = find(manifests, "NetworkPolicy", "canvas")["spec"]

    assert policy["podSelector"] == {"matchLabels": {"app": "canvas"}}
    assert policy["ingress"] == [
        {
            "from": [
                {"podSelector": {"matchLabels": {"app": "login"}}},
                {"podSelector": {"matchLabels": {"app": "harness-helper"}}},
            ],
            "ports": [{"port": 8000, "protocol": "TCP"}],
        }
    ]


def test_nothing_reaches_the_helper_and_it_reaches_little(
    manifests: list[Manifest],
) -> None:
    policy = find(manifests, "NetworkPolicy", "harness-helper")["spec"]
    dns, openhands, internet = policy["egress"]

    assert policy["podSelector"] == {"matchLabels": {"app": "harness-helper"}}
    assert policy["policyTypes"] == ["Ingress", "Egress"]
    assert "ingress" not in policy
    assert {port["port"] for port in dns["ports"]} == {53}
    assert openhands == {
        "to": [{"podSelector": {"matchLabels": {"app": "canvas"}}}],
        "ports": [{"port": 8000, "protocol": "TCP"}],
    }
    (destination,) = internet["to"]
    assert set(destination["ipBlock"]["except"]) == PRIVATE_NETWORKS
    assert internet["ports"] == [{"port": 443, "protocol": "TCP"}]


def test_agent_only_reaches_the_kubernetes_api_on_private_networks(
    manifests: list[Manifest],
) -> None:
    policy = find(manifests, "NetworkPolicy", "canvas")["spec"]
    dns, internet, kubernetes = policy["egress"]

    assert {port["port"] for port in dns["ports"]} == {53}
    (destination,) = internet["to"]
    assert destination["ipBlock"]["cidr"] == "0.0.0.0/0"
    assert set(destination["ipBlock"]["except"]) == PRIVATE_NETWORKS
    (api,) = kubernetes["to"]
    assert api == {"ipBlock": {"cidr": "KUBERNETES_API/32"}}
    assert kubernetes["ports"] == [{"port": 6443, "protocol": "TCP"}]


def test_certificate_checks_are_allowed(manifests: list[Manifest]) -> None:
    policy = find(manifests, "NetworkPolicy", "certificate-checks")["spec"]

    assert policy["podSelector"] == {
        "matchLabels": {"acme.cert-manager.io/http01-solver": "true"}
    }
    assert policy["ingress"][0]["ports"] == [{"port": 8089, "protocol": "TCP"}]


def test_visitors_only_reach_the_login(manifests: list[Manifest]) -> None:
    ingresses = [m for m in manifests if m["kind"] == "Ingress"]
    services = {
        path["backend"]["service"]["name"]
        for ingress in ingresses
        for rule in ingress["spec"]["rules"]
        for path in rule["http"]["paths"]
    }

    assert services == {"login", "sandbox-login"}
    assert not [
        m
        for m in manifests
        if m["kind"] == "Service" and m["spec"].get("type", "ClusterIP") != "ClusterIP"
    ]


def test_login_matches_the_hetzner_one(manifests: list[Manifest]) -> None:
    compose = yaml.safe_load((PROJECT / "infra/edge/compose.yaml").read_text())
    hetzner = compose["services"]["oauth2-proxy"]
    pod = find(manifests, "Deployment", "login")["spec"]["template"]["spec"]
    login = container(pod, "oauth2-proxy")
    env = {item["name"]: item["value"] for item in login["env"]}
    different = {
        "OAUTH2_PROXY_HTTP_ADDRESS": "0.0.0.0:4180",
        # Only the cluster has a task board
        "OAUTH2_PROXY_UPSTREAMS": "http://canvas:8000,http://board:8010/board-api/",
        "OAUTH2_PROXY_API_ROUTES": "^/(api|board-api)/",
        "OAUTH2_PROXY_TRUSTED_PROXY_IPS": "10.42.0.0/16",
        "OAUTH2_PROXY_CUSTOM_TEMPLATES_DIR": "/etc/login-pages",
    }
    shared = {
        name: value
        for name, value in hetzner["environment"].items()
        if not value.startswith("${")
    }

    assert env == {**shared, **different}
    assert login["envFrom"] == [{"secretRef": {"name": "login"}}]
    assert login["image"] == hetzner["image"]


def test_a_deploy_shows_our_page_instead_of_a_502(manifests: list[Manifest]) -> None:
    pod = find(manifests, "Deployment", "login")["spec"]["template"]["spec"]
    login = container(pod, "oauth2-proxy")
    env = {item["name"]: item["value"] for item in login["env"]}
    volume = mounts(login)[env["OAUTH2_PROXY_CUSTOM_TEMPLATES_DIR"]]
    source = next(v for v in pod["volumes"] if v["name"] == volume)["configMap"]
    pages = find(manifests, "ConfigMap", source["name"])["data"]

    # The login looks for this file, and quietly uses its own page without it
    assert set(pages) == {"error.html"}
    # A `refresh` alone asks nothing when the address has a #, as sign-in links do
    assert "location.reload()" in pages["error.html"]


def test_a_login_finishes_its_requests_before_it_stops(
    manifests: list[Manifest],
) -> None:
    for name in ("login", "sandbox-login"):
        pod = find(manifests, "Deployment", name)["spec"]["template"]["spec"]
        for item in containers(pod):
            # Done by Kubernetes, because the image has no `sleep`
            assert item["lifecycle"] == {"preStop": {"sleep": {"seconds": 5}}}


def test_images_are_pinned(manifests: list[Manifest]) -> None:
    for pod in pod_specs(manifests):
        for item in containers(pod):
            assert "@sha256:" in item["image"], item["name"]


def test_everything_is_in_one_namespace(manifests: list[Manifest]) -> None:
    namespaces = {
        m["metadata"].get("namespace") for m in manifests if m["kind"] != "Namespace"
    }
    assert namespaces == {"openhands"}


def test_the_pages_are_not_mounted(manifests: list[Manifest]) -> None:
    """A change to one would restart OpenHands. The deploy sends them instead."""
    names = {m["metadata"]["name"] for m in manifests if m["kind"] == "ConfigMap"}

    assert not [n for n in names if n.startswith(("chat-extras", "task-board"))]


def test_openhands_loads_our_fork_before_its_own_module(canvas: Manifest) -> None:
    """OpenHands puts each folder before the last, so ours has to come last."""
    env = {e["name"]: e.get("value") for e in container(canvas, "canvas")["env"]}
    folders = str(env["OH_EXTRA_PYTHON_PATH"]).split(":")
    mounted = {m["mountPath"]: m for m in container(canvas, "canvas")["volumeMounts"]}
    script = Path(COPY_COMMAND[-1])

    assert folders[0] == "/opt/agent-canvas/tools"
    assert folders[-1] == str(script.parent)
    assert f"{folders[1]}/harness" in mounted
    assert mounted[folders[-1]]["readOnly"]


def test_every_file_of_the_fork_is_deployed(manifests: list[Manifest]) -> None:
    files = {
        name
        for m in manifests
        if m["kind"] == "ConfigMap"
        and m["metadata"]["name"].startswith(("openhands-start", "harness-src"))
        for name in m["data"]
    }

    assert {"canvas_ui_tool.py", "fork-session.mjs", "claude_fork.py"} <= files


def test_a_review_may_take_as_long_as_it_asks_for(canvas: Manifest) -> None:
    env = {e["name"]: e.get("value") for e in container(canvas, "canvas")["env"]}

    assert env["AUTOMATION_MAX_RUN_DURATION"] == str(TIME_LIMIT_SECONDS)


def test_the_agents_pod_has_nothing_of_the_harness_helper(canvas: Manifest) -> None:
    """Neither its secrets and records, nor its code: a change to that would restart
    OpenHands."""
    used = set(re.findall(r"'(?:secretName|name)': '([^']+)'", str(canvas)))
    folders = {
        m.get("subPath")
        for c in containers(canvas)
        for m in c.get("volumeMounts", [])
        if m["name"] == "state"
    }

    assert not used & {"notion", "approver", "approver-key"}
    assert not [name for name in used if name.startswith("helper-")]
    # Without a subPath, a container would see every folder on the volume
    assert not folders & {None, "notion-station", "notion-view"}


def test_only_the_harness_helper_gets_its_settings_and_records(
    helper: Manifest,
) -> None:
    volumes = {v["name"]: v for v in helper["volumes"]}
    readers = {c["name"] for c in containers(helper) if "notion" in mounts(c).values()}
    keepers = {c["name"] for c in containers(helper) if "state" in mounts(c).values()}
    folders = {
        m["subPath"]: m.get("readOnly", False)
        for m in container(helper, "harness-helper")["volumeMounts"]
        if m["name"] == "state"
    }

    assert readers == keepers == {"harness-helper"}
    # Not the agents' files, or the folder that holds the Claude login
    assert folders == {"notion-station": False, "notion-view": True}
    assert volumes["state"]["persistentVolumeClaim"] == {"claimName": "state-canvas-0"}
    # Without Notion settings, it must still start
    assert volumes["notion"]["secret"] == {
        "secretName": "notion",
        "optional": True,
        "defaultMode": 0o440,
    }


def test_there_are_never_two_harness_helpers(
    manifests: list[Manifest], helper: Manifest
) -> None:
    """Both could start the same task, or answer the same approval."""
    spec = find(manifests, "Deployment", "harness-helper")["spec"]
    run = (APP / "harness-helper.sh").read_text()
    longest_pass = int(re.findall(r"timeout (\d+) ", run)[0])
    loop = container(helper, "harness-helper")["command"][-1]

    assert spec.get("replicas", 1) == 1
    assert spec["strategy"] == {"type": "Recreate"}
    # That only covers a deploy. A deleted pod gets a successor while it still works
    lock = re.findall(r"flock -n -E 0 (\S+) sh /opt/harness-helper/run.sh", loop)
    assert [str(Path(one).parent) for one in lock] == ["/var/lib/notion-station"]
    # Kubernetes would otherwise stop it in the middle of a pass
    assert helper["terminationGracePeriodSeconds"] > longest_pass


def test_the_harness_helper_asks_openhands_through_its_service(
    manifests: list[Manifest], helper: Manifest
) -> None:
    env = {
        e["name"]: e.get("value") for e in container(helper, "harness-helper")["env"]
    }
    service = find(manifests, "Service", "canvas")
    (port,) = service["spec"]["ports"]

    assert env["OPENHANDS_URL"] == f"http://canvas:{port['port']}"


def test_the_notion_services_are_not_the_agent(
    canvas: Manifest, helper: Manifest, board: Manifest
) -> None:
    agent, token_job = (
        container(canvas, name)["securityContext"]["runAsUser"]
        for name in ("canvas", "github-token")
    )
    services = [*containers(helper), *containers(board)]
    users = {item["securityContext"]["runAsUser"] for item in services}

    assert len(users) == len(services) == 4
    assert agent not in {*users, token_job}


@pytest.mark.parametrize("layer", ["domain", "adaptor", "interactor"])
def test_the_cluster_gets_every_file_of_the_harness_helper(
    manifests: list[Manifest], helper: Manifest, board: Manifest, layer: str
) -> None:
    package = PROJECT / "src/harness_helper"
    source = next(
        m
        for m in manifests
        if m["kind"] == "ConfigMap"
        and m["metadata"]["name"].startswith(f"helper-{layer}-")
    )
    files = {path.name for path in (package / layer).glob("*.py")}

    assert set(source["data"]) == files
    for item in (container(helper, "harness-helper"), *containers(board)):
        assert mounts(item)[f"/opt/harness/src/harness_helper/{layer}"] == (
            f"helper-{layer}"
        )


@pytest.fixture(scope="module")
def board(manifests: list[Manifest]) -> Manifest:
    spec: Manifest = find(manifests, "Deployment", "board")["spec"]
    pod: Manifest = spec["template"]["spec"]
    return pod


def test_the_board_gets_only_the_notion_settings_and_the_switch(
    board: Manifest,
) -> None:
    item = container(board, "board")
    outside = {
        v["name"]: v
        for v in board["volumes"]
        if "configMap" not in v and v["name"] in mounts(item).values()
    }
    folders = {
        m["subPath"]: m.get("readOnly", False)
        for m in item["volumeMounts"]
        if m["name"] == "state"
    }

    assert "envFrom" not in item
    assert not any("valueFrom" in e for e in item["env"])
    assert outside == {
        "notion": {
            "name": "notion",
            # Without Notion settings, the board must still start
            "secret": {"secretName": "notion", "optional": True, "defaultMode": 0o440},
        },
        "state": {
            "name": "state",
            "persistentVolumeClaim": {"claimName": "state-canvas-0"},
        },
    }
    # It may only write down which view the owner chose, not switch the service on
    assert folders == {"notion-station": True, "notion-view": False}


def test_the_notion_service_reads_the_view_chosen_on_the_board(
    helper: Manifest, board: Manifest
) -> None:
    station = container(helper, "harness-helper")
    item = container(board, "board")

    def view_folder(each: Manifest) -> Manifest:
        (mount,) = [
            m for m in each["volumeMounts"] if m.get("subPath") == "notion-view"
        ]
        env = {e["name"]: e.get("value") for e in each["env"]}
        assert mount["mountPath"] == env["VIEW_DIRECTORY"]
        found: Manifest = mount
        return found

    assert view_folder(station)["readOnly"] is True
    assert "readOnly" not in view_folder(item)
    # The file is for the owner and the group
    groups = {c["securityContext"]["runAsGroup"] for c in (station, item)}
    assert len(groups) == 1


def test_services_can_read_the_secrets_they_get(
    canvas: Manifest, helper: Manifest, board: Manifest
) -> None:
    """Without an fsGroup, a file with mode 0440 is only for root."""
    for pod in (canvas, helper, board):
        group = pod["securityContext"]["fsGroup"]
        secrets = {
            v["name"]
            for v in pod["volumes"]
            if v.get("secret", {}).get("defaultMode") == 0o440
        }
        readers = [c for c in containers(pod) if secrets & {*mounts(c).values()}]
        assert readers
        assert {c["securityContext"]["runAsGroup"] for c in readers} == {group}


def test_the_board_answers_only_openhands_own_page(
    manifests: list[Manifest], board: Manifest
) -> None:
    env = {e["name"]: e["value"] for e in container(board, "board")["env"]}
    (rule,) = find(manifests, "Ingress", "openhands")["spec"]["rules"]

    assert env["UI_HOST"] == rule["host"]


def test_only_the_login_and_pi_roams_button_can_reach_the_board(
    manifests: list[Manifest],
) -> None:
    policy = find(manifests, "NetworkPolicy", "board")["spec"]
    login = find(manifests, "NetworkPolicy", "login")["spec"]
    ports = [{"port": 8010, "protocol": "TCP"}]
    to_board = {
        "to": [{"podSelector": {"matchLabels": {"app": "board"}}}],
        "ports": ports,
    }

    assert policy["podSelector"] == {"matchLabels": {"app": "board"}}
    assert policy["ingress"] == [
        {"from": [{"podSelector": {"matchLabels": {"app": "login"}}}], "ports": ports},
        {
            "from": [
                {
                    "namespaceSelector": {
                        "matchLabels": {"kubernetes.io/metadata.name": "pi-roam"}
                    },
                    "podSelector": {"matchLabels": {"app": "roam"}},
                }
            ],
            "ports": [{"port": 8011, "protocol": "TCP"}],
        },
    ]
    assert to_board in login["egress"]


def test_the_board_only_reaches_the_internet(manifests: list[Manifest]) -> None:
    dns, internet = find(manifests, "NetworkPolicy", "board")["spec"]["egress"]

    assert {port["port"] for port in dns["ports"]} == {53}
    (destination,) = internet["to"]
    assert set(destination["ipBlock"]["except"]) == PRIVATE_NETWORKS
    assert internet["ports"] == [{"port": 443, "protocol": "TCP"}]


def test_each_sandbox_leads_through_a_login_to_its_own_port(
    manifests: list[Manifest], canvas: Manifest
) -> None:
    pod = find(manifests, "Deployment", "sandbox-login")["spec"]["template"]["spec"]
    rules = find(manifests, "Ingress", "sandbox")["spec"]["rules"]
    canvas_env = {e["name"]: e.get("value") for e in container(canvas, "canvas")["env"]}
    urls = canvas_env["SANDBOX_URLS"].split(",")

    assert len(urls) == len(rules) == len(pod["containers"]) == 3
    for number, (url, rule, login) in enumerate(
        zip(urls, rules, pod["containers"], strict=True), start=1
    ):
        env = {e["name"]: e["value"] for e in login["env"]}
        backend = rule["http"]["paths"][0]["backend"]["service"]
        assert url == f"https://{rule['host']}"
        assert env["OAUTH2_PROXY_REDIRECT_URL"] == f"{url}/oauth2/callback"
        assert env["OAUTH2_PROXY_HTTP_ADDRESS"] == f"0.0.0.0:{4180 + number}"
        assert backend["port"] == {"number": 4180 + number}
        assert env["OAUTH2_PROXY_UPSTREAMS"] == f"http://sandbox:{8100 + number}"


def test_sandboxes_let_in_the_same_people_with_another_cookie(
    manifests: list[Manifest],
) -> None:
    def settings(name: str) -> list[dict[str, str]]:
        pod = find(manifests, "Deployment", name)["spec"]["template"]["spec"]
        emails = {"name": "emails", "secret": {"secretName": "login-emails"}}
        assert emails in pod["volumes"]
        return [{e["name"]: e["value"] for e in c["env"]} for c in pod["containers"]]

    (openhands,) = settings("login")
    allowed_to_differ = {
        "OAUTH2_PROXY_HTTP_ADDRESS",
        "OAUTH2_PROXY_UPSTREAMS",
        "OAUTH2_PROXY_UPSTREAM_TIMEOUT",
        "OAUTH2_PROXY_API_ROUTES",
        "OAUTH2_PROXY_COOKIE_NAME",
        # There, a 502 means that the agent's app isn't running
        "OAUTH2_PROXY_CUSTOM_TEMPLATES_DIR",
    }
    for sandbox in settings("sandbox-login"):
        for name in set(openhands) - allowed_to_differ:
            assert sandbox[name] == openhands[name], name
        assert (
            sandbox["OAUTH2_PROXY_COOKIE_NAME"]
            != (openhands["OAUTH2_PROXY_COOKIE_NAME"])
        )


def test_the_sandbox_login_cannot_reach_openhands_itself(
    manifests: list[Manifest],
) -> None:
    ports = [{"port": port, "protocol": "TCP"} for port in (8101, 8102, 8103)]
    entry = find(manifests, "NetworkPolicy", "sandbox")["spec"]
    login = find(manifests, "NetworkPolicy", "sandbox-login")["spec"]
    to_canvas = [
        rule
        for rule in login["egress"]
        if rule["to"] == [{"podSelector": {"matchLabels": {"app": "canvas"}}}]
    ]

    assert entry["ingress"] == [
        {
            "from": [{"podSelector": {"matchLabels": {"app": "sandbox-login"}}}],
            "ports": ports,
        }
    ]
    assert [rule["ports"] for rule in to_canvas] == [ports]


def test_sandboxes_are_remembered_on_the_volume(canvas: Manifest) -> None:
    item = container(canvas, "canvas")
    env = {e["name"]: e.get("value") for e in item["env"]}
    hook = item["lifecycle"]["postStart"]["exec"]["command"][-1]

    folder = str(Path(env["SANDBOX_STATE"] or "").parent)
    assert mounts(item)[folder] == "state"
    # A hook that fails or waits would keep OpenHands from starting
    assert "restore" in hook
    assert hook.rstrip().endswith("exit 0")


def test_only_two_services_get_the_key_that_can_approve(
    manifests: list[Manifest], helper: Manifest, board: Manifest
) -> None:
    """With it, an agent could approve anything on GitHub."""
    found = {
        c["name"]: {path: name for path, name in mounts(c).items() if "approv" in name}
        for pod in pod_specs(manifests)
        for c in containers(pod)
        if "approver" in mounts(c).values() or "approver-key" in mounts(c).values()
    }
    places = {"/etc/approver/settings": "approver", "/etc/approver/key": "approver-key"}

    assert found == {"harness-helper": places, "approver": places}
    folders = {
        c["name"]: e["value"]
        for pod in (helper, board)
        for c in containers(pod)
        for e in c.get("env", [])
        if e["name"] == "APPROVER_FOLDER"
    }
    assert folders == {"harness-helper": "/etc/approver"}
    # It needs no records, so it can't change the ones of the harness helper
    assert "state" not in mounts(container(board, "approver")).values()
