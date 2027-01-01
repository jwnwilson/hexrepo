"""Services call webhooks without the Auth0 login, so the filter in front of Pi Roam
lets through nothing else, and never anything that says who is calling."""

import re

import pytest
from rendered import RENDER, Manifest, container, find, mounts

APP = RENDER.parents[1] / "infra/app"
CONFIG = re.sub(r"^ *#.*\n", "", (APP / "hooks.conf").read_text(), flags=re.MULTILINE)
PATH = "/x/superdao.automations/hook"
# What the plugin reads: engine/auth.ts and engine/webhook-event.ts
HEADERS = {
    "Authorization",
    "Content-Type",
    "Idempotency-Key",
    "Webhook-Id",
    "Webhook-Signature",
    "Webhook-Timestamp",
    "X-Event-Type",
    "X-GitHub-Delivery",
    "X-GitHub-Event",
    "X-Hub-Signature-256",
    "X-Trigger-Token",
}


def test_only_webhooks_go_round_the_login(manifests: list[Manifest]) -> None:
    (rule,) = find(manifests, "Ingress", "pi-roam")["spec"]["rules"]
    backends = {
        path["path"]: (path["pathType"], path["backend"]["service"]["name"])
        for path in rule["http"]["paths"]
    }

    assert backends == {"/": ("Prefix", "login"), PATH: ("Prefix", "hooks")}


@pytest.mark.parametrize(
    ("path", "is_passed"),
    [
        (f"{PATH}/01a2cee1-c169-733f-88b2-8cc85b60f376", True),
        (f"{PATH}/", False),
        (f"{PATH}/a/b", False),
        (f"/w{PATH}/a", False),
        ("/x/superdao-automations/hook/a", False),
        ("/_pi-roam/sign-in/auth0/", False),
    ],
)
def test_passes_on_only_the_webhooks_own_path(path: str, is_passed: bool) -> None:
    (passed,) = re.findall(r"location ~ (\S+) \{", CONFIG)

    assert bool(re.search(passed.replace("(?<", "(?P<"), path)) is is_passed


def test_passes_on_nothing_else() -> None:
    locations = dict(re.findall(r"location (.*?) \{\n(.*?)\n    \}", CONFIG, re.DOTALL))
    (webhook,) = (body for name, body in locations.items() if name.startswith("~"))

    assert locations["/"].strip() == "return 404;"
    assert "if ($request_method != POST) { return 405; }" in webhook
    # Written out, so that what Pi Roam gets is what was compared. The last ? drops
    # the query
    assert f"rewrite ^ {PATH}/$automation? break;" in webhook
    assert re.findall(r"proxy_pass (.*);", CONFIG) == ["http://roam:8799"]


def test_passes_on_only_the_headers_that_the_plugin_reads() -> None:
    """Pi Roam signs in whoever X-Forwarded-Email names, and the ingress gives every
    call an X-Request-ID, which would make a repeated alert look like a new one."""
    sent = dict(re.findall(r"proxy_set_header (\S+) (\S+);", CONFIG))

    assert "proxy_pass_request_headers off;" in CONFIG
    assert sent.pop("Host") == "$host"
    assert sent == {name: f"$http_{name.lower().replace('-', '_')}" for name in HEADERS}


def test_the_filter_reaches_only_pi_roam(manifests: list[Manifest]) -> None:
    policy = find(manifests, "NetworkPolicy", "hooks")["spec"]
    login = find(manifests, "NetworkPolicy", "login")["spec"]

    assert policy["podSelector"] == {"matchLabels": {"app": "hooks"}}
    assert policy["policyTypes"] == ["Ingress", "Egress"]
    assert [rule["from"] for rule in policy["ingress"]] == [login["ingress"][0]["from"]]
    assert policy["ingress"][0]["ports"] == [{"port": 8080, "protocol": "TCP"}]
    # DNS and Pi Roam, but not the internet
    assert policy["egress"] == login["egress"][:2]


def test_the_filter_holds_no_secret(manifests: list[Manifest]) -> None:
    pod = find(manifests, "Deployment", "hooks")["spec"]["template"]["spec"]
    item = container(pod, "filter")

    assert pod["automountServiceAccountToken"] is False
    assert not [volume for volume in pod["volumes"] if "secret" in volume]
    assert set(mounts(item)) == {"/etc/nginx/nginx.conf", "/tmp"}
    assert item["securityContext"]["readOnlyRootFilesystem"] is True


def test_its_memory_is_enough_for_a_raspberry_pi() -> None:
    # nginx needs eight memory pages for each, and refuses to start with less. They are 16 KB
    # on a Raspberry Pi, and 4 KB on the computers that test this
    sizes = re.findall(r"zone=\w+:(\d+)k", CONFIG)

    assert len(sizes) == 2
    assert all(int(size) >= 8 * 16 for size in sizes)
