"""make verify must check every sandbox, and never take silence for an answer."""

import re
from pathlib import Path

import pytest
from stand_ins import run, stand_in

# Every check passes, except a command that contains $BROKEN
KUBECTL = r"""
echo "$*" >> "$(dirname "$0")/calls"
if [[ -n "${BROKEN:-}" && "$*" == *"$BROKEN"* ]]; then exit 1; fi
case "$*" in
  "get node "*) echo "${NODE_ADDRESS-10.0.0.7}" ;;
  "get endpointslices"*) echo 203.0.113.7 ;;
  "get pod roam-0 "*) echo 203.0.113.20 ;;
  "get pod -n pi-roam -l app=sandbox-manager "*) echo sandbox-manager-1 ;;
  "get pod sandbox-manager-1 "*) echo 203.0.113.25 ;;
  # What the manager may do
  "create -f -"*) echo "${ALLOWED-false}" ;;
  "get pod sandbox-"*) index=${3#sandbox-}; echo "203.0.113.3$index" ;;
  "get deployment "*) echo deployment.apps/one ;;
esac
"""
CURL = r"""
if [[ -n "${BROKEN:-}" && "$*" == *"$BROKEN"* ]]; then echo "${STATUS:-000}"; exit; fi
case "$*" in
  *"-X POST "*/x/superdao.automations/hook/*) echo 401; exit ;;
  */x/superdao.automations/hook/*) echo 405; exit ;;
esac
echo 302
"""


@pytest.fixture
def checked(project: Path) -> Path:
    stand_in(project, "kubectl", KUBECTL)
    stand_in(project, "curl", CURL)
    stand_in(project, "sleep", "")
    (project / "infra/app/sandbox-defaults").write_text("3 4 4")
    return project


@pytest.mark.parametrize("number", [1, 3])
def test_checks_each_sandbox(checked: Path, number: int) -> None:
    (checked / "infra/app/sandbox-defaults").write_text(f"{number} 4 4")

    code, output = run(checked, "verify.sh")

    assert code == 0, output
    lines = re.findall(r"^ok    (sandbox-\d) (.*)$", output, re.MULTILINE)
    others = {"cannot reach the other sandboxes"} if number > 1 else set()
    wanted = {
        "cannot reach the router",
        "cannot reach the node's SSH",
        "cannot reach the node's kubelet",
        "cannot reach the Kubernetes API",
        "cannot reach Pi Roam",
        "cannot reach the sandbox manager",
        "holds none of the server's secrets",
        "accepts SSH from Pi Roam",
        "has a preview with a valid certificate",
        "has a preview that needs the login",
    } | others
    pairs = {(f"sandbox-{index}", one) for index in range(number) for one in wanted}
    assert sorted(lines) == sorted(pairs)


@pytest.mark.parametrize(
    ("env", "failed"),
    [
        (
            {"BROKEN": "sandbox-pi-2.", "STATUS": "200"},
            "sandbox-1 has a preview that needs the login",
        ),
        (
            {"BROKEN": "203.0.113.30:2222"},
            "sandbox-1 cannot reach the other sandboxes",
        ),
        (
            {"BROKEN": "exec -n pi-roam sandbox-2 -c docker"},
            "sandbox-2 holds none of the server's secrets",
        ),
        ({"BROKEN": "/dev/tcp/whisper/10300"}, "Pi Roam reaches Whisper"),
        ({"BROKEN": "whisper.pi-roam:10300"}, "OpenHands cannot reach Whisper"),
        ({"BROKEN": "deployment/whisper"}, "Whisper cannot reach the internet"),
        ({"ALLOWED": "true"}, "the sandbox manager cannot read secrets"),
        # No answer isn't "no"
        ({"ALLOWED": ""}, "the sandbox manager cannot change Pi Roam"),
        ({"BROKEN": "-l app=sandbox-manager"}, "Can't look up"),
        # As if the filter were missing, and the login answered
        ({"BROKEN": "-X POST", "STATUS": "403"}, "webhooks need their secret"),
        # Without its address, a check that expects no answer would always pass
        ({"BROKEN": "get pod sandbox-1"}, "Can't look up sandbox-1's address"),
    ],
)
def test_one_problem_fails_it(checked: Path, env: dict[str, str], failed: str) -> None:
    code, output = run(checked, "verify.sh", **env)

    assert code == 1
    assert failed in output
    assert f"ok    {failed}" not in output


@pytest.mark.parametrize(
    ("connected", "fails"), [("0.000000", False), ("0.004213", True)]
)
def test_a_busy_app_is_not_out_of_reach(
    checked: Path, connected: str, fails: bool
) -> None:
    """curl gives up with 28 as well when it connected, but got no answer in time."""
    in_openhands = (
        'if [[ "$*" == "exec -n openhands "* ]]; then sh -c "${@: -1}"; exit; fi'
    )
    silent = f"""case "$*" in
  *api.github.com*) exit 0 ;;
  *//*.pi-roam:*) echo {connected}; exit 28 ;;
esac"""
    stand_in(checked, "kubectl", f"{in_openhands}\n{KUBECTL}")
    stand_in(checked, "curl", f"{silent}\n{CURL}")

    code, output = run(checked, "verify.sh")

    assert code == int(fails), output
    for app in ("Pi Roam", "Whisper"):
        assert (f"ok    OpenHands cannot reach {app}\n" in output) is not fails


def test_a_rented_server_has_no_router_or_openhands(checked: Path) -> None:
    target = checked.parent / "raspberry_kube/targets/home/target.env"
    text = target.read_text().replace('"openhands pi_roam"', "pi_roam")
    target.write_text(text)

    code, output = run(checked, "verify.sh", NODE_ADDRESS="203.0.113.7")

    assert code == 0, output
    assert "router" not in output
    assert "OpenHands" not in output
    assert "ok    agent cannot reach the node's SSH" in output
    assert "ok    Pi Roam reaches Whisper" in output
    assert "ok    Whisper cannot reach the internet" in output
