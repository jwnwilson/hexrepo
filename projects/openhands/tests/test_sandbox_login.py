"""The agent's app sees the sandbox's cookie, so it must not open OpenHands."""

import base64
from pathlib import Path

from dotenv import dotenv_values

from harness.sandbox_login import COOKIE_SECRET, SHARED, main

EDGE = {name: f"value-{name.lower()}" for name in SHARED} | {
    COOKIE_SECRET: "the-secret-of-the-openhands-login",
    "OAUTH2_PROXY_REDIRECT_URL": "https://ui.example.com/oauth2/callback",
}


def test_shares_the_application_but_not_the_cookie_secret(tmp_path: Path) -> None:
    source, target = tmp_path / "edge.env", tmp_path / "sandbox.env"
    source.write_text("".join(f"{name}={value}\n" for name, value in EDGE.items()))

    main(source, target)
    first = target.read_text()
    main(source, target)

    # The same each time, or every deploy would restart OpenHands
    assert target.read_text() == first
    assert target.stat().st_mode & 0o777 == 0o600
    made = dotenv_values(target)
    assert set(made) == {*SHARED, COOKIE_SECRET}
    assert all(made[name] == EDGE[name] for name in SHARED)
    assert made[COOKIE_SECRET] != EDGE[COOKIE_SECRET]
    # The login only accepts 16, 24 or 32 bytes
    assert len(base64.urlsafe_b64decode(made[COOKIE_SECRET] or "")) == 32
