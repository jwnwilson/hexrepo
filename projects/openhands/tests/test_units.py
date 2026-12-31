import os
import re
import subprocess
from configparser import RawConfigParser
from pathlib import Path

import pytest

from harness.weekly_review import TIME_LIMIT_SECONDS

HOST_DIR = Path(__file__).resolve().parents[1] / "infra" / "host"


class RepeatedKeys(dict[str, str]):
    """systemd allows a key more than once; keep every value."""

    def __setitem__(self, key: str, value: str) -> None:
        previous = self.get(key)
        joined = [*previous, *value] if isinstance(value, list) and previous else value
        super().__setitem__(key, joined)


def load_unit(name: str) -> RawConfigParser:
    parser = RawConfigParser(strict=False, dict_type=RepeatedKeys)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    parser.read_string((HOST_DIR / name).read_text())
    return parser


@pytest.fixture(scope="module")
def canvas() -> RawConfigParser:
    return load_unit("agent-canvas.service")


def test_canvas_runs_as_the_unprivileged_user(canvas: RawConfigParser) -> None:
    assert canvas["Service"]["User"] == "agent"
    assert canvas["Service"]["NoNewPrivileges"] == "yes"


def test_canvas_gives_its_key_to_the_page_on_this_machine_only(
    canvas: RawConfigParser,
) -> None:
    assert canvas["Service"]["ExecStart"].endswith("agent-canvas --host 127.0.0.1")
    assert canvas["Service"]["EnvironmentFile"] == "/etc/harness/canvas.env"


def test_canvas_restarts_and_starts_at_boot(canvas: RawConfigParser) -> None:
    assert canvas["Service"]["Restart"] == "on-failure"
    assert canvas["Install"]["WantedBy"] == "multi-user.target"


def test_canvas_uses_the_agents_own_docker(canvas: RawConfigParser) -> None:
    assert (
        "DOCKER_HOST=unix:///run/user/1100/docker.sock"
        in canvas["Service"]["Environment"]
    )


def test_token_outlives_the_job_that_writes_it() -> None:
    service = load_unit("github-token.service")["Service"]

    assert service["Group"] == "agent"
    assert service["RuntimeDirectory"] == "harness"
    assert service["RuntimeDirectoryPreserve"] == "yes"


def test_token_refreshes_at_boot_and_well_before_it_expires() -> None:
    timer = load_unit("github-token.timer")

    assert timer["Timer"]["OnBootSec"] == "15s"
    assert timer["Timer"]["OnUnitActiveSec"] == "30min"
    assert timer["Install"]["WantedBy"] == "timers.target"


@pytest.fixture(scope="module")
def helper() -> RawConfigParser:
    return load_unit("harness-helper.service")


def test_harness_helper_is_not_root_or_the_agent(helper: RawConfigParser) -> None:
    service = helper["Service"]

    assert service["DynamicUser"] == "yes"
    # Only to read the GitHub token
    assert service["SupplementaryGroups"] == "agent"


def test_harness_helper_keeps_its_records_private(helper: RawConfigParser) -> None:
    service = helper["Service"]

    # Still the old name, or the switch and the records would be lost
    assert service["User"] == service["StateDirectory"] == "notion-station"
    assert service["StateDirectoryMode"] == "0700"


def test_harness_helper_does_nothing_until_it_is_set_up(
    helper: RawConfigParser,
) -> None:
    assert helper["Unit"]["ConditionPathExists"] == "/etc/harness/notion.env"


def test_the_board_shares_only_the_harness_helpers_user() -> None:
    """Only that user can see whether the service is switched on."""
    service = load_unit("task-board.service")["Service"]

    assert service["DynamicUser"] == "yes"
    assert service["User"] == service["StateDirectory"] == "notion-station"
    assert service["StateDirectoryMode"] == "0700"
    assert "SupplementaryGroups" not in service
    # Never the agent's key or the login's secrets
    assert service["EnvironmentFile"] == "/etc/harness/notion.env"


@pytest.mark.parametrize("unit", ["task-board.socket", "task-board.service"])
def test_there_is_no_board_without_notion(unit: str) -> None:
    assert load_unit(unit)["Unit"]["ConditionPathExists"] == "/etc/harness/notion.env"


def test_the_board_starts_at_boot() -> None:
    assert load_unit("task-board.socket")["Install"]["WantedBy"] == "sockets.target"


@pytest.mark.parametrize("has_notion", [True, False])
def test_a_deploy_restarts_the_board_with_the_new_settings(
    tmp_path: Path, has_notion: bool
) -> None:
    install = (HOST_DIR / "install.sh").read_text()
    if has_notion:
        (tmp_path / "notion.env").touch()
    functions = re.findall(
        r"^(?:start_task_board|install_apps)\(\) \{.*?^\}",
        install.replace("/etc/harness/notion.env", str(tmp_path / "notion.env")),
        re.MULTILINE | re.DOTALL,
    )
    assert len(functions) == 2
    script = "\n".join(
        [
            "set -euo pipefail",
            "id() { true; }",
            'systemctl() { echo "systemctl $*"; }',
            'systemd-run() { echo "apps ${*: -2}"; }',
            *functions,
            "start_task_board",
            "install_apps",
        ]
    )

    result = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    # Together, or a request in between starts the service again, and then systemd
    # refuses to start the socket
    assert lines[:2] == [
        "systemctl stop task-board.socket task-board.service",
        "systemctl enable --now task-board.socket",
    ]
    apps = "chat-extras task-board" if has_notion else "harness.canvas_app chat-extras"
    assert lines[-1] == f"apps {apps}"


def test_notion_is_checked_every_30_seconds() -> None:
    timer = load_unit("harness-helper.timer")

    assert timer["Timer"]["OnCalendar"] == "*:*:0/30"
    # systemd is up to a minute late otherwise
    assert timer["Timer"]["AccuracySec"] == "1s"
    assert timer["Install"]["WantedBy"] == "timers.target"


@pytest.mark.parametrize("is_installed", [True, False])
def test_a_deploy_replaces_the_service_with_the_old_name(
    tmp_path: Path, is_installed: bool
) -> None:
    """Both at once would start every task twice."""
    install = (HOST_DIR / "install.sh").read_text()
    function = re.search(
        r"^remove_notion_station\(\) \{.*?^\}", install, re.MULTILINE | re.DOTALL
    )
    assert function
    units = ("notion-station.timer", "notion-station.service")
    if is_installed:
        for unit in units:
            (tmp_path / unit).touch()
    script = f"""set -euo pipefail
UNIT_DIR={tmp_path}
systemctl() {{ echo "$*"; }}
{function[0]}
remove_notion_station"""

    result = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, check=True
    )

    stopped = [f"disable --now {unit}" for unit in units] if is_installed else []
    assert result.stdout.splitlines() == [*stopped, "daemon-reload"]
    assert not list(tmp_path.iterdir())
    new = install.index("systemctl enable --now harness-helper.timer")
    assert install.rindex("  remove_notion_station\n") < new


def test_new_tasks_stay_off_until_someone_switches_them_on() -> None:
    install = (HOST_DIR / "install.sh").read_text()

    assert "/var/lib/notion-station" not in install
    assert "rm -f /etc/harness/notion.env" in install


def test_switching_tasks_on_first_creates_the_folder_for_the_switch() -> None:
    makefile = (HOST_DIR.parents[1] / "Makefile").read_text()

    # systemd creates the folder when the service first runs
    assert (
        "sudo systemctl start harness-helper && sudo touch $(NOTION_SWITCH)" in makefile
    )


def test_a_failed_app_install_does_not_stop_the_server_install() -> None:
    install = (HOST_DIR / "install.sh").read_text()
    deploy = (HOST_DIR.parents[1] / "scripts/deploy.sh").read_text()

    assert "cp -R apps infra src" in deploy
    assert re.search(r"-m harness\.canvas_app .*\|\|\n +echo .*not installed", install)
    assert re.search(r"  start_task_board \|\|\n +echo .*did not start", install)
    # Restarting OpenHands comes first, because the App is sent to it
    restart = install.index("systemctl restart agent-canvas.service")
    assert restart < install.rindex("install_apps")


def test_the_two_installs_review_the_skills_on_different_days() -> None:
    """They read the same pull requests, so the second must see the first's."""
    project = HOST_DIR.parents[1]
    scripts = (HOST_DIR / "install.sh", project / "scripts/k3s-deploy.sh")
    command = r"-m harness\.weekly_review --day (\w+) \|\|\n +echo .*not scheduled"
    days = [re.findall(command, script.read_text()) for script in scripts]

    assert days == [["monday"], ["thursday"]]


def test_a_review_may_take_as_long_as_it_asks_for(canvas: RawConfigParser) -> None:
    limit = f"AUTOMATION_MAX_RUN_DURATION={TIME_LIMIT_SECONDS}"

    assert limit in canvas["Service"]["Environment"]


@pytest.mark.parametrize("blocked", [False, True])
def test_only_the_agent_writes_in_its_own_folder(tmp_path: Path, blocked: bool) -> None:
    """Root would follow a link the agent left there."""
    install = (HOST_DIR / "install.sh").read_text()
    function = re.search(
        r"^install_agent_instructions\(\) \{.*?^\}", install, re.MULTILINE | re.DOTALL
    )
    assert function
    if blocked:
        (tmp_path / ".claude").write_text("in the way")
    # Fails if anything is written without as_agent
    script = f"""set -euo pipefail
    install() {{ exit 9; }}; cp() {{ exit 9; }}
    as_agent() {{ echo as_agent; env HOME="$AGENT_HOME" "$@"; }}
    {function[0]}
    install_agent_instructions
    """

    result = subprocess.run(
        ["bash", "-c", script],
        env={
            **os.environ,
            "AGENT_HOME": str(tmp_path),
            "RELEASE_DIR": str(HOST_DIR.parents[1]),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "as_agent" in result.stdout
    if blocked:
        assert "instructions were not installed" in result.stderr
    else:
        written = (tmp_path / ".claude/CLAUDE.md").read_text()
        assert written == (HOST_DIR.parent / "agent/CLAUDE.md").read_text()
