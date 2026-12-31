"""Terraform forgets what it made if its state is lost, or shared by mistake."""

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CLUSTER = (
    "projects/openhands/infra/k3s/tf",
    "projects/pi_roam/infra/tf",
    "projects/raspberry_kube/infra/tf/aws/dns",
    "projects/raspberry_kube/infra/tf/edge",
)
STATE = re.compile(
    r'backend "s3" \{.*?bucket\s*=\s*"([^"]+)".*?key\s*=\s*"([^"]+)"', re.DOTALL
)


def states() -> dict[str, tuple[str, ...]]:
    listed = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "*.tf"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    # Pi Roam links to OpenHands' files, so a link counts for its own folder too
    found = {path: STATE.search((REPO / path).read_text()) for path in listed}
    return {
        str(Path(path).parent): match.groups() for path, match in found.items() if match
    }


def test_the_cluster_can_be_managed_from_any_computer() -> None:
    assert set(CLUSTER) <= set(states())


def test_no_two_folders_share_a_state() -> None:
    used = list(states().values())

    assert len(used) == len(set(used))
