"""Runs the real script, with a stand-in for npm that packs a made-up release."""

import os
import subprocess
from pathlib import Path

import pytest

from harness.claude_fork import TESTED_VERSION

SCRIPT = Path(__file__).parents[1] / "scripts/check-canvas.sh"
RELEASE = {
    "message box": '"data-testid":"interactive-chat-box"',
    "agent messages": '"data-testid":`${e}-message`',
    "settings link in the sidebar": '"data-testid":"backend-selector-settings-link"',
    "settings link in the narrow sidebar": '"data-testid":"collapsed-settings-link"',
    "Replies tab": "registerConversationPanel(e){}",
    "task board page": "registerPage(e){}",
    "following a conversation": 'Error("watch needs a listener function.")',
    "image access": 'post("/api/auth/workspace-session")',
    "changed files": "get(`/api/git/changes`)",
    "file comparison": "get(`/api/git/diff`)",
}
DEFAULTS = f'{{"agentServer": "{TESTED_VERSION}"}}'
NPM = """#!/bin/bash
[[ "$*" == "pack --silent @openhands/agent-canvas@9.9.9" ]] || exit 1
tar -czf release.tgz -C RELEASE package && echo release.tgz
"""


def check(
    tmp_path: Path, code: list[str], *args: str, defaults: str = DEFAULTS
) -> tuple[int, str]:
    build = tmp_path / "package/build/assets"
    build.mkdir(parents=True)
    for number, line in enumerate(code):
        (build / f"{number}.js").write_text(line)
    config = tmp_path / "package/config"
    config.mkdir()
    (config / "defaults.json").write_text(defaults)
    (tmp_path / "npm").write_text(NPM.replace("RELEASE", str(tmp_path)))
    (tmp_path / "npm").chmod(0o755)
    result = subprocess.run(
        [SCRIPT, *args],
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr


def test_accepts_a_release_with_everything(tmp_path: Path) -> None:
    status, output = check(tmp_path, list(RELEASE.values()), "9.9.9")

    assert status == 0, output
    for name in RELEASE:
        assert f"ok    {name}" in output


@pytest.mark.parametrize("missing", RELEASE)
def test_names_what_a_release_is_missing(tmp_path: Path, missing: str) -> None:
    code = [line for name, line in RELEASE.items() if name != missing]

    status, output = check(tmp_path, code, "9.9.9")

    assert status == 1
    assert f"FAIL  {missing}" in output
    assert output.count("ok    ") == len(code) + 1  # And forking


def test_needs_a_version(tmp_path: Path) -> None:
    status, output = check(tmp_path, [])

    assert status == 1
    assert "make check-canvas VERSION=" in output


def test_reports_a_release_that_cannot_be_downloaded(tmp_path: Path) -> None:
    status, output = check(tmp_path, [], "0.0.0")

    assert status == 1
    assert "Couldn't download 0.0.0" in output


def test_reports_a_server_that_forking_was_not_tested_with(tmp_path: Path) -> None:
    code = list(RELEASE.values())

    status, output = check(tmp_path, code, "9.9.9", defaults='{"agentServer": "9"}')

    assert status == 1
    assert "FAIL  forking" in output
