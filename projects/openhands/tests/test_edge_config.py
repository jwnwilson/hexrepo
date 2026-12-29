"""Nothing may reach OpenHands without passing the login first."""

from pathlib import Path
from typing import Any

import pytest
import yaml

EDGE_DIR = Path(__file__).resolve().parents[1] / "infra" / "edge"
LOGIN_URL = "http://127.0.0.1:4180"
CANVAS_URL = "http://127.0.0.1:8000"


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

    assert backends == {LOGIN_URL}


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
