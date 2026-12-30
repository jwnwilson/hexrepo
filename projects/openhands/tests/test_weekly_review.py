import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from harness import weekly_review
from harness.agent_profile import PROFILES

KEY = "example-backend-key-0123456789abcdef"
API = weekly_review.AUTOMATIONS
PROFILE_ID = "aa74ffae-7165-4278-96bf-1ad0d674a45e"
SCRIPT = ".agents/skills/improve-skills/scripts/collect.py"
Sent = list[tuple[str, str, dict[str, Any]]]


@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCAL_BACKEND_API_KEY", KEY)
    monkeypatch.setattr("time.sleep", lambda _: None)


def run(
    *args: str,
    existing: tuple[dict[str, str], ...] = (),
    profile: str | None = PROFILE_ID,
    write_status: int = 200,
) -> tuple[int, Sent]:
    sent: Sent = []

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Session-API-Key"] == KEY
        if request.method != "GET":
            sent.append((request.method, request.url.path, json.loads(request.content)))
            return httpx.Response(write_status, json={})
        if request.url.path == PROFILES:
            return httpx.Response(200, json={"active_agent_profile_id": profile})
        return httpx.Response(200, json={"automations": list(existing)})

    client = httpx.Client(transport=httpx.MockTransport(answer), base_url="http://x")
    return weekly_review.main(args, client), sent


def test_schedules_the_review_with_the_chosen_agent() -> None:
    status, sent = run("--day", "monday")

    assert status == 0
    [(method, path, body)] = sent
    assert (method, path) == ("POST", f"{API}/preset/prompt")
    assert body["name"] == weekly_review.NAME
    assert body["agent_profile_id"] == PROFILE_ID
    assert body["trigger"] == {
        "type": "cron",
        "schedule": "0 6 * * 1",
        "timezone": "Europe/London",
    }


def test_a_deploy_updates_it_without_turning_it_back_on() -> None:
    other = {"id": "1", "name": "Something else"}
    ours = {"id": "2", "name": weekly_review.NAME}

    status, sent = run("--day", "thursday", existing=(other, ours))

    assert status == 0
    [(method, path, body)] = sent
    assert (method, path) == ("PATCH", f"{API}/2")
    assert body["trigger"]["schedule"] == "0 6 * * 4"
    assert not {"state", "enabled"} & set(body)


def test_signing_in_to_claude_keeps_the_day() -> None:
    _, sent = run(existing=({"id": "2", "name": weekly_review.NAME},))

    [(method, _, body)] = sent
    assert method == "PATCH"
    assert body["agent_profile_id"] == PROFILE_ID
    assert "trigger" not in body


@pytest.mark.parametrize(
    ("args", "options", "message"),
    [
        ((), {}, "Run the deploy first"),
        (("--day", "monday"), {"profile": None}, "has no agent chosen"),
        (("--day", "monday"), {"write_status": 422}, "OpenHands answered 422"),
    ],
)
def test_reports_why_it_was_not_scheduled(
    args: tuple[str, ...],
    options: dict[str, Any],
    message: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    status, _ = run(*args, **options)

    assert status == 1
    assert message in caplog.text
    assert KEY not in caplog.text


def test_the_collector_can_recognise_the_reviews_own_chats() -> None:
    """Otherwise each review would learn from the one before."""
    repo = Path(__file__).resolve().parents[3]

    assert f'"{weekly_review.OPENING}"' in (repo / SCRIPT).read_text()
    assert weekly_review.PROMPT.startswith(weekly_review.OPENING)
    assert SCRIPT in weekly_review.PROMPT
