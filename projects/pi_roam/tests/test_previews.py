"""Each sandbox shows its work at an address of its own, only to the owner. The
agent's code runs there, so it must not learn who visits or get into the login."""

import json
import re
import subprocess

import pytest
import yaml
from rendered import (
    PRIVATE_NETWORKS,
    RENDER,
    Manifest,
    container,
    find,
    mounts,
    readers,
    render,
)

APP = RENDER.parents[1] / "infra/app"
OPENHANDS = RENDER.parents[2] / "openhands/infra/k3s/app/sandbox.yaml"
LOGIN_PORT = 4180
PREVIEW_PORT = 8101
LOGINS_OWN = ["__Host-sandbox", "__Host-sandbox_0", "__Host-sandbox_12"]
LOGINS_OWN += ["__Host-sandbox_csrf"]


@pytest.fixture(scope="module")
def three() -> list[Manifest]:
    return render("3")


def previews(manifests: list[Manifest], kind: str) -> dict[str, Manifest]:
    """By the number in their label, which a deploy uses to find old ones."""
    found = {
        m["metadata"]["labels"]["pi-roam/preview"]: m
        for m in manifests
        if m["kind"] == kind and m["metadata"]["name"].startswith("preview-")
    }
    assert found
    return found


def pod(deployment: Manifest) -> Manifest:
    found: Manifest = deployment["spec"]["template"]["spec"]
    return found


def settings(item: Manifest) -> dict[str, str]:
    return {i["name"]: i["value"] for i in item["env"]}


def test_each_sandbox_has_its_own_address(three: list[Manifest]) -> None:
    ingresses = previews(three, "Ingress")
    services = previews(three, "Service")
    deployments = previews(three, "Deployment")
    policies = previews(three, "NetworkPolicy")
    assert (
        list(ingresses)
        == list(services)
        == list(deployments)
        == list(policies)
        == ["1", "2", "3"]
    )
    for number, ingress in ingresses.items():
        name, sandbox = f"preview-{number}", f"sandbox-{int(number) - 1}"
        labels = {"app": "preview-login", "pi-roam/preview": number}
        host = f"sandbox-pi-{number}.jwnwilson.co.uk"
        (rule,) = ingress["spec"]["rules"]
        (path,) = rule["http"]["paths"]
        login = settings(container(pod(deployments[number]), "oauth2-proxy"))
        network = policies[number]["spec"]

        assert rule["host"] == host
        assert path["backend"]["service"] == {
            "name": name,
            "port": {"number": LOGIN_PORT},
        }
        assert services[number]["spec"]["selector"] == labels
        template = deployments[number]["spec"]["template"]
        assert template["metadata"]["labels"] == labels
        assert login["OAUTH2_PROXY_REDIRECT_URL"] == f"https://{host}/oauth2/callback"
        assert login["OAUTH2_PROXY_UPSTREAMS"] == "http://127.0.0.1:8080"
        filter_settings = settings(container(pod(deployments[number]), "filter"))
        assert filter_settings["SANDBOX"] == f"{sandbox}.sandbox"
        # Even if a login or filter had the wrong address, it reaches no other one
        assert network["podSelector"] == {"matchLabels": labels}
        assert network["egress"][1] == {
            "to": [
                {
                    "podSelector": {
                        "matchLabels": {
                            "app": "sandbox",
                            "statefulset.kubernetes.io/pod-name": sandbox,
                        }
                    }
                }
            ],
            "ports": [{"port": PREVIEW_PORT, "protocol": "TCP"}],
        }


def test_each_address_has_its_own_certificate(three: list[Manifest]) -> None:
    # Sharing one would replace it, for all of them, whenever the number changes
    for number, ingress in previews(three, "Ingress").items():
        assert ingress["spec"]["tls"] == [
            {
                "hosts": [f"sandbox-pi-{number}.jwnwilson.co.uk"],
                "secretName": f"preview-{number}-tls",
            }
        ]


def test_previews_ask_for_the_same_login_as_openhands(three: list[Manifest]) -> None:
    openhands = pod(
        next(
            m
            for m in yaml.safe_load_all(OPENHANDS.read_text())
            if m["kind"] == "Deployment"
        )
    )["containers"][0]
    addresses = {
        "OAUTH2_PROXY_HTTP_ADDRESS",
        "OAUTH2_PROXY_UPSTREAMS",
        "OAUTH2_PROXY_REDIRECT_URL",
    }
    expected = settings(openhands)
    for deployment in previews(three, "Deployment").values():
        ours = settings(container(pod(deployment), "oauth2-proxy"))

        assert {n for n in expected | ours if expected.get(n) != ours.get(n)} == (
            addresses
        )
        for secret in ("preview-login", "login-emails"):
            assert readers(pod(deployment), secret) == {"oauth2-proxy"}


def test_a_preview_never_learns_who_visits(three: list[Manifest]) -> None:
    config = (APP / "preview.conf").read_text()
    removed = set(re.findall(r'^ *proxy_set_header (\S+) "";$', config, re.MULTILINE))

    # What oauth2-proxy, ingress-nginx and Traefik can add
    assert removed >= {
        "Authorization",
        "Forwarded",
        *(f"X-Auth-Request-{n}" for n in ("User", "Email", "Groups", "Access-Token")),
        *(f"X-Forwarded-{n}" for n in ("User", "Email", "Groups", "Access-Token")),
        *(f"X-Forwarded-{n}" for n in ("For", "Host", "Port", "Proto", "Server")),
        "X-Forwarded-Preferred-Username",
        "X-Original-Forwarded-For",
        "X-Real-IP",
    }
    assert "proxy_set_header Cookie $app_cookies;" in config
    for deployment in previews(three, "Deployment").values():
        login = settings(container(pod(deployment), "oauth2-proxy"))
        assert login["OAUTH2_PROXY_PASS_USER_HEADERS"] == "false"
        assert login["OAUTH2_PROXY_PASS_BASIC_AUTH"] == "false"


def run_filter(request: Manifest) -> Manifest:
    """Calls both functions of the real file, as nginx does."""
    script = f"""
      const {{ default: filter }} = await import({json.dumps(str(APP / "preview.js"))});
      const r = {json.dumps(request)};
      const cookies = filter.appCookies(r);
      filter.keepLoginCookies(r);
      console.log(JSON.stringify({{ cookies, set: r.headersOut["Set-Cookie"] }}));
    """
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    result: Manifest = json.loads(done.stdout)
    return result


def test_the_login_and_the_app_only_have_their_own_cookies() -> None:
    logins = [f"{name}=secret" for name in LOGINS_OWN]
    # Looks like the login's, or is one that a browser sends without its name
    apps = ["a=1", "__Host-sandbox-theme=dark", "x=__Host-sandbox=y", "z="]

    for sent, kept in (
        ([*logins, *apps], apps),
        ([*apps, *logins], apps),
        ([logins[0], apps[0], logins[1], apps[1]], apps[:2]),
        (logins, []),
        (apps, apps),
        ([], []),
    ):
        request = {"Cookie": "; ".join(sent)} if sent else {}
        # A browser drops the space, and sends a nameless cookie's value as it is
        answers = [f"{one}; Path=/; Secure" for one in sent]
        tricks = [" __Host-sandbox=x; Path=/", "=__Host-sandbox=x", "__Host-sandbox"]

        result = run_filter(
            {"headersIn": request, "headersOut": {"Set-Cookie": answers + tricks}}
        )

        assert result["cookies"] == "; ".join(kept)
        assert result["set"] == [f"{one}; Path=/; Secure" for one in kept]


def test_only_the_login_reaches_a_preview(three: list[Manifest]) -> None:
    ways_in = [
        rule
        for rule in find(three, "NetworkPolicy", "sandbox")["spec"]["ingress"]
        if rule["ports"] != [{"port": 2222, "protocol": "TCP"}]
    ]
    assert ways_in == [
        {
            "from": [{"podSelector": {"matchLabels": {"app": "preview-login"}}}],
            "ports": [{"port": PREVIEW_PORT, "protocol": "TCP"}],
        }
    ]
    like = find(three, "NetworkPolicy", "login")["spec"]
    for policy in previews(three, "NetworkPolicy").values():
        assert policy["spec"]["policyTypes"] == ["Ingress", "Egress"]
        # Port 4180 from the ingress. DNS and Auth0 on the way out
        assert policy["spec"]["ingress"] == like["ingress"]
        dns, _, auth0 = policy["spec"]["egress"]
        assert [dns, auth0] == [like["egress"][0], like["egress"][2]]
        assert set(auth0["to"][0]["ipBlock"]["except"]) == PRIVATE_NETWORKS
    for deployment in previews(three, "Deployment").values():
        item = container(pod(deployment), "filter")
        assert "ports" not in item
        assert mounts(item)["/etc/nginx/templates/nginx.conf.template"]
    # Not from the network, or a visitor could go round the login
    config = (APP / "preview.conf").read_text()
    assert re.findall(r"^ *listen (.*);$", config, re.MULTILINE) == ["127.0.0.1:8080"]


def test_a_quiet_page_keeps_its_connection(three: list[Manifest]) -> None:
    config = (APP / "preview.conf").read_text()

    for way in ("read", "send"):
        assert f"proxy_{way}_timeout 3600s;" in config
        for ingress in previews(three, "Ingress").values():
            name = f"nginx.ingress.kubernetes.io/proxy-{way}-timeout"
            assert ingress["metadata"]["annotations"][name] == "3600"


def test_names_never_clash_with_openhands() -> None:
    openhands = {
        rule["host"]
        for m in yaml.safe_load_all(OPENHANDS.read_text())
        if m["kind"] == "Ingress"
        for rule in m["spec"]["rules"]
    }
    ours = {
        rule["host"]
        for ingress in previews(render("5"), "Ingress").values()
        for rule in ingress["spec"]["rules"]
    }

    assert len(ours) == 5
    assert not ours & openhands
    assert not [host for host in ours if re.match(r"sandbox-\d", host)]
