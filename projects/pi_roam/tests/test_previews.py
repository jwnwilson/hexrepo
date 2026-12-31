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
# The login's own. Many apps have a /ping or /ready
PING = "/__preview-login/ping"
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
        # The nginx in front of it, in the same pod
        "OAUTH2_PROXY_TRUSTED_PROXY_IPS",
        # Out of the app's way
        "OAUTH2_PROXY_PING_PATH",
        "OAUTH2_PROXY_READY_PATH",
    }
    expected = settings(openhands)
    for deployment in previews(three, "Deployment").values():
        ours = settings(container(pod(deployment), "oauth2-proxy"))

        assert ours["OAUTH2_PROXY_HTTP_ADDRESS"] == "127.0.0.1:4181"
        assert ours["OAUTH2_PROXY_TRUSTED_PROXY_IPS"] == "127.0.0.1"
        assert ours["OAUTH2_PROXY_PING_PATH"] == PING
        assert ours["OAUTH2_PROXY_READY_PATH"] == "/__preview-login/ready"
        for probe in ("readinessProbe", "livenessProbe"):
            request = container(pod(deployment), "oauth2-proxy")[probe]["httpGet"]
            assert request == {"path": PING, "port": LOGIN_PORT}

        assert {n for n in expected | ours if expected.get(n) != ours.get(n)} == (
            addresses
        )
        for secret in ("preview-login", "login-emails"):
            assert readers(pod(deployment), secret) == {"oauth2-proxy"}


def test_a_preview_never_learns_who_visits(three: list[Manifest]) -> None:
    config = (APP / "preview.conf").read_text()
    after_login = config[config.index("listen 127.0.0.1:8080;") :]
    removed = re.findall(r'^ *proxy_set_header (\S+) "";$', after_login, re.MULTILINE)

    # What oauth2-proxy, ingress-nginx and Traefik can add about the visitor. Nothing
    # else: many apps use Authorization, or build links from X-Forwarded-Proto.
    names = ("Access-Token", "Email", "Groups", "Preferred-Username", "User")
    assert sorted(removed) == sorted(
        [
            "Forwarded",
            *(f"X-Auth-Request-{name}" for name in names),
            *(f"X-Forwarded-{name}" for name in names),
            "X-Forwarded-For",
            "X-Original-Forwarded-For",
            "X-Real-IP",
        ]
    )
    assert "proxy_set_header Cookie $app_cookies;" in after_login
    for deployment in previews(three, "Deployment").values():
        login = settings(container(pod(deployment), "oauth2-proxy"))
        assert login["OAUTH2_PROXY_PASS_USER_HEADERS"] == "false"
        assert login["OAUTH2_PROXY_PASS_BASIC_AUTH"] == "false"


def test_a_page_cannot_ask_the_login_who_visits() -> None:
    """Its scripts run in the visitor's browser, so they have the visitor's session."""
    config = (APP / "preview.conf").read_text()
    (closed,) = re.findall(r"location ~\* (\S+) \{ return 404; \}", config)

    # nginx decodes and tidies the path before it compares
    for path in ("userinfo", "UserInfo", "userinfo/", "auth", "sign_out"):
        assert re.search(closed, f"/oauth2/{path}", re.IGNORECASE), path
    # The login needs these. The last one is an app's own
    for path in ("start", "callback", "sign_in", "static/x.css", "authorization/x"):
        assert not re.search(closed, f"/oauth2/{path}", re.IGNORECASE), path


def test_every_way_to_the_login_is_filtered() -> None:
    """A location with a line of its own of either kind loses all the server's."""
    config = (APP / "preview.conf").read_text()
    config = re.sub(r"^ *#.*\n", "", config, flags=re.MULTILINE)
    front = config[config.index("listen 4180;") : config.index("listen 127.0.0.1:8080")]
    locations = re.findall(r"location (.*?) \{(.*?)\}", front, re.DOTALL)
    for_all = re.sub(r"location .*? \{.*?\}", "", front, flags=re.DOTALL)

    assert set(re.findall(r"proxy_(?:set|hide)_header (.*);", for_all)) == {
        # The login adds the email address to every answer
        "GAP-Auth",
        "Host $http_host",
        "Upgrade $http_upgrade",
        "Connection $connection_header",
        # One line, even if there were more, or preview.js would miss some
        "Cookie $http_cookie",
        'X-Auth-Request-Redirect ""',
        'X-Forwarded-Uri ""',
    }
    assert not [name for name, body in locations if "_header" in body]
    # nginx compares the decoded path but passes on the original, which the login could
    # read as another one. So the exact path is written out.
    assert {
        name: re.findall(r"proxy_pass (.*);", body) for name, body in locations
    } == {
        "~* ^/oauth2/(auth|sign_out|userinfo)/*$": [],
        f"= {PING}": [f"http://127.0.0.1:4181{PING}"],
        "/": ["http://127.0.0.1:4181"],
    }


@pytest.mark.parametrize(
    ("query", "is_refused"),
    [
        ("allowed_emails=me@example.com", True),
        ("a=1&allowed%5Femail_%64omains=example.com", True),
        ("a=%zz;allowed_groups", True),
        ("allowed+emails=1&q=allowed_emails&my_allowed_emails=1", False),
        (None, False),
    ],
)
def test_a_page_cannot_guess_who_visits(query: str | None, is_refused: bool) -> None:
    """At any address, the login answers 403 if the visitor isn't in these."""
    request = {"headersIn": {}, "headersOut": {}, "variables": {"args": query}}

    assert run_filter(request)["guesses"] == ("1" if is_refused else "")


def run_filter(request: Manifest) -> Manifest:
    """Calls the functions of the real file, as nginx does."""
    script = f"""
      const {{ default: filter }} = await import({json.dumps(str(APP / "preview.js"))});
      const r = {json.dumps(request)};
      const cookies = filter.appCookies(r);
      filter.keepLoginCookies(r);
      const set = r.headersOut["Set-Cookie"];
      const guesses = r.variables && filter.guessesVisitor(r);
      console.log(JSON.stringify({{ cookies, set, guesses }}));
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
        assert item["ports"] == [{"name": "http", "containerPort": LOGIN_PORT}]
        assert mounts(item)["/etc/nginx/templates/nginx.conf.template"]
        # Only what is in front of it can reach the login
        assert "ports" not in container(pod(deployment), "oauth2-proxy")
    # What passes on to the sandbox isn't open to the network, or a visitor could go
    # round the login. What is in front of the login takes only pods, like the login did
    config = (APP / "preview.conf").read_text()
    front, after_login = re.split(r"listen 127\.0\.0\.1:8080;", config)
    assert re.findall(r"^ *listen (.*);$", config, re.MULTILINE) == [
        str(LOGIN_PORT),
        "127.0.0.1:8080",
    ]
    assert re.findall(r"proxy_pass (.*);", after_login) == ["http://$sandbox:8101"]
    assert re.findall(r"(?:allow|deny) .*;", front) == [
        "allow 10.42.0.0/16;",
        "deny all;",
    ]


@pytest.mark.parametrize(
    ("request_", "is_refused"),
    [
        ("same-site cors GET", True),
        ("same-site no-cors GET", True),
        ("same-site navigate GET", False),
        # A form
        ("same-site navigate POST", True),
        ("same-origin navigate POST", False),
        ("same-origin cors GET", False),
        ("  POST", False),
    ],
)
def test_other_previews_may_only_link_here(request_: str, is_refused: bool) -> None:
    config = (APP / "preview.conf").read_text()
    (refused,) = re.findall(r'"~(.*)" 1;', config)

    assert bool(re.search(refused, request_)) is is_refused


@pytest.mark.parametrize(
    ("origin", "is_refused"),
    [
        ("https://sandbox-pi-1.example.com", False),
        ("https://sandbox-pi-2.example.com", True),
        ("null", True),
        ("", True),
    ],
)
def test_only_its_own_pages_open_a_websocket(origin: str, is_refused: bool) -> None:
    config = (APP / "preview.conf").read_text()
    ordinary, own = re.findall(r'"~(.*)" "";', config)
    socket = f"websocket|{origin}|https://sandbox-pi-1.example.com"

    assert re.search(ordinary, socket[len("websocket") :])
    assert not re.search(ordinary, socket)
    assert bool(re.search(own, socket)) is not is_refused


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
