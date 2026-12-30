"""Nothing may reach OpenHands without passing the login first."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from test_units import HOST_DIR, load_unit

EDGE_DIR = Path(__file__).resolve().parents[1] / "infra" / "edge"
LOGIN_URL = "http://127.0.0.1:4180"
CANVAS_URL = "http://127.0.0.1:8000"
BOARD_LOGIN_URL = "http://127.0.0.1:4181"
BOARD_SOCKET = Path("/run/task-board/board.sock")


@pytest.fixture(scope="module")
def services() -> dict[str, Any]:
    compose = yaml.safe_load((EDGE_DIR / "compose.yaml").read_text())
    return dict(compose["services"])


@pytest.fixture(scope="module")
def traefik(services: dict[str, Any]) -> list[str]:
    return list(services["traefik"]["command"])


@pytest.fixture(scope="module")
def login(services: dict[str, Any]) -> dict[str, str]:
    return dict(services["oauth2-proxy"]["environment"])


@pytest.fixture(scope="module")
def board_login(services: dict[str, Any]) -> dict[str, str]:
    return dict(services["board-login"]["environment"])


@pytest.fixture(scope="module")
def routes() -> dict[str, Any]:
    return dict(yaml.safe_load((EDGE_DIR / "routes.yaml").read_text())["http"])


def test_only_port_443_listens_publicly(
    traefik: list[str], login: dict[str, str]
) -> None:
    addresses = [
        arg
        for arg in traefik
        if arg.startswith("--entrypoints.") and ".address=" in arg
    ]

    assert addresses == ["--entrypoints.web.address=:443"]
    assert login["OAUTH2_PROXY_HTTP_ADDRESS"] == "127.0.0.1:4180"


def test_every_route_goes_through_login(routes: dict[str, Any]) -> None:
    backends = {
        server["url"]
        for service in routes["services"].values()
        for server in service["loadBalancer"]["servers"]
    }

    assert backends == {LOGIN_URL, BOARD_LOGIN_URL}


def test_only_the_boards_own_paths_go_to_its_login(routes: dict[str, Any]) -> None:
    rules = {r["service"]: r["rule"] for r in routes["routers"].values()}
    host = 'Host(`{{ env "UI_HOST" }}`)'

    assert rules == {
        "login": host,
        "board-login": f"{host} && PathPrefix(`/board-api/`)",
    }


def test_the_board_has_the_same_login_as_openhands(
    login: dict[str, str], board_login: dict[str, str]
) -> None:
    """One sign-in opens both, and neither lets in anyone the other wouldn't."""
    own = {
        "OAUTH2_PROXY_HTTP_ADDRESS": "127.0.0.1:4181",
        "OAUTH2_PROXY_UPSTREAMS": f"unix://{BOARD_SOCKET}",
        "OAUTH2_PROXY_API_ROUTES": "^/board-api/",
    }

    assert board_login == {**login, **own}


def test_only_the_boards_login_can_open_its_socket(services: dict[str, Any]) -> None:
    """The agent runs on this machine too, so an open port would let it in."""
    socket = load_unit("task-board.socket")["Socket"]
    folder = str(BOARD_SOCKET.parent)
    mounts = {name: str(service["volumes"]) for name, service in services.items()}

    assert socket["ListenStream"] == str(BOARD_SOCKET)
    assert socket["SocketMode"] == "0600"
    # So that the socket's owner and the container's user can't drift apart
    install = (HOST_DIR / "install.sh").read_text()
    user = services["board-login"]["user"]
    assert f"\nBOARD_LOGIN_UID={user}\n" in install
    assert f'--uid "$BOARD_LOGIN_UID" {socket["SocketUser"]}\n' in install
    assert [name for name in mounts if folder in mounts[name]] == ["board-login"]


def test_login_forwards_only_to_canvas(login: dict[str, str]) -> None:
    assert login["OAUTH2_PROXY_UPSTREAMS"] == CANVAS_URL


def test_login_is_limited_to_an_email_list(login: dict[str, str]) -> None:
    assert "OAUTH2_PROXY_AUTHENTICATED_EMAILS_FILE" in login
    assert "OAUTH2_PROXY_EMAIL_DOMAINS" not in login
    assert login["OAUTH2_PROXY_INSECURE_OIDC_ALLOW_UNVERIFIED_EMAIL"] == "false"


def test_no_path_skips_login(login: dict[str, str]) -> None:
    assert not [name for name in login if "SKIP_AUTH" in name]


def test_session_cookie_is_bound_to_this_host(login: dict[str, str]) -> None:
    assert login["OAUTH2_PROXY_COOKIE_NAME"].startswith("__Host-")
    assert login["OAUTH2_PROXY_COOKIE_SECURE"] == "true"
    assert "OAUTH2_PROXY_COOKIE_DOMAINS" not in login


def test_traefik_has_no_dashboard_or_docker_access(
    traefik: list[str], services: dict[str, Any]
) -> None:
    assert not [arg for arg in traefik if "--api" in arg or "providers.docker" in arg]
    assert "docker.sock" not in str(services)


def test_images_are_pinned(services: dict[str, Any]) -> None:
    assert all("@sha256:" in service["image"] for service in services.values())


def test_containers_return_after_a_reboot(services: dict[str, Any]) -> None:
    assert {service["restart"] for service in services.values()} == {"unless-stopped"}


def test_logging_in_always_asks_who_you_are(login: dict[str, str]) -> None:
    """Auth0 remembers people, so logging out would let them straight back in.
    The cluster's logins must match this one: see test_k3s_manifests.py."""
    assert login["OAUTH2_PROXY_PROMPT"] == "login"
