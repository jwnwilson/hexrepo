"""A change to our plugin or the task rules goes live without restarting Pi Roam."""

import re
import subprocess
from pathlib import Path

import pytest
import yaml
from rendered import Manifest, containers, find, pod_specs
from stand_ins import DIGEST, OTHER_DIGEST, recorded, run

PROJECT = Path(__file__).resolve().parents[1]
RULES = PROJECT.parent / "openhands/src/harness_helper"
IN_POD = {
    "agent-tasks": "/opt/pi-plugins/agent-tasks/src",
    "rules-domain": "/opt/harness-helper/src/harness_helper/domain",
    "rules-adaptor": "/opt/harness-helper/src/harness_helper/adaptor",
    "rules-interactor": "/opt/harness-helper/src/harness_helper/interactor",
}


@pytest.fixture(scope="module")
def code() -> dict[str, set[str]]:
    """The files in each config map."""
    rendered = subprocess.run(
        ["kubectl", "kustomize", "--load-restrictor", "LoadRestrictionsNone"]
        + [str(PROJECT / "infra/app/code")],
        capture_output=True,
        text=True,
        check=True,
    )
    maps = yaml.safe_load_all(rendered.stdout)
    return {one["metadata"]["name"]: set(one["data"]) for one in maps}


def test_the_cluster_gets_every_file(code: dict[str, set[str]]) -> None:
    # A forgotten one stops the plugin from loading
    plugin = {
        path.name
        for path in (PROJECT / "plugin").iterdir()
        # Not the types of the board's page, which only the checks need
        if path.suffix in {".ts", ".tsx", ".css"} and ".d.ts" not in path.name
    }
    layers = ("domain", "adaptor", "interactor")
    rules = {
        f"rules-{one}": {path.name for path in (RULES / one).glob("*.py")}
        for one in layers
    }

    assert code == {"agent-tasks": plugin | {"plugin.json", "board-page.js"}, **rules}


def test_the_agent_cannot_change_the_code(manifests: list[Manifest]) -> None:
    pod = find(manifests, "StatefulSet", "roam")["spec"]["template"]["spec"]
    # Names that stay the same, or each change would restart the pod
    volumes = {
        v["configMap"]["name"]: v["name"]
        for v in pod["volumes"]
        if v.get("configMap", {}).get("name") in IN_POD
    }

    assert set(volumes) == set(IN_POD)
    for item in containers(pod):
        found = [
            m for m in item.get("volumeMounts", []) if m["name"] in volumes.values()
        ]
        # Whole folders: Kubernetes never updates a file mounted with subPath
        expected = [
            {"name": volumes[name], "mountPath": path, "readOnly": True}
            for name, path in IN_POD.items()
        ]
        assert found == (expected if item["name"] == "roam" else [])


def test_the_sandboxes_have_an_image_setting_of_their_own(
    manifests: list[Manifest],
) -> None:
    digests = {
        item["name"]: item["image"].split("@")[-1]
        for pod in pod_specs(manifests)
        for item in containers(pod)
        if "/pi-roam:" in item["image"]
    }

    # "model" copies what Whisper knows, for Pi Roam's dictation
    assert digests.pop("roam") == digests.pop("model") == "IMAGE_DIGEST"
    assert set(digests.values()) == {"SANDBOX_IMAGE_DIGEST"}


NEW = "// new\n"
LOADED = re.compile(r"^exec roam-0 .* pi-roam apply$", re.MULTILINE)


def change_plugin(project: Path, text: str) -> None:
    file = project / "plugin/worker.ts"
    file.write_text(file.read_text() + text)


def in_pod(project: Path) -> str:
    return (project / f"bin/pod{IN_POD['agent-tasks']}/worker.ts").read_text()


def test_a_deploy_loads_the_new_code_once_the_pod_has_it(cluster: Path) -> None:
    assert run(cluster, "deploy.sh")[0] == 0
    change_plugin(cluster, NEW)

    code, output = run(cluster, "deploy.sh")

    assert code == 0, output
    assert in_pod(cluster).endswith(NEW)
    steps = recorded(cluster, "calls")
    assert len(LOADED.findall(steps)) == 2
    # A pod that starts must find its code
    assert steps.rindex("apply --server-side") < steps.rindex("apply -f -")


@pytest.mark.parametrize("problem", ["BROKEN", "EXITS"])
def test_a_plugin_that_fails_to_load_brings_back_the_old_one(
    cluster: Path, problem: str
) -> None:
    assert run(cluster, "deploy.sh")[0] == 0
    before = in_pod(cluster)
    # And a file that the old version didn't have
    change_plugin(cluster, f"// {problem}\n")
    code_folder = cluster / "infra/app/code/kustomization.yaml"
    added = "- ../../../plugin/worker.ts\n      - extra.ts=../../../plugin/worker.ts\n"
    text = code_folder.read_text()
    code_folder.write_text(text.replace("- ../../../plugin/worker.ts\n", added))

    code, output = run(cluster, "deploy.sh")

    assert code == 1
    assert "The old version is back" in output
    assert "Deployed" not in output
    assert in_pod(cluster) == before
    assert not (cluster / f"bin/pod{IN_POD['agent-tasks']}/extra.ts").exists()


def test_a_plugin_that_stops_pi_roam_from_starting_goes_too(cluster: Path) -> None:
    """A deploy that also restarts Pi Roam, which doesn't start without its plugin."""
    assert run(cluster, "deploy.sh")[0] == 0
    change_plugin(cluster, "// BROKEN\n")

    code, output = run(cluster, "deploy.sh", NEEDS_THE_PLUGIN="yes")

    assert code == 1
    assert "Pi Roam runs, with the old plugin" in output
    assert "BROKEN" not in recorded(cluster, "maps.json")


@pytest.mark.parametrize(
    ("problem", "says_it_runs"), [({}, True), ({"APPLY_FAILS": "yes"}, False)]
)
def test_refused_manifests_take_the_new_code_back_too(
    cluster: Path, problem: dict[str, str], says_it_runs: bool
) -> None:
    """Or it would stay without a check, and count as the old version next time."""
    assert run(cluster, "deploy.sh")[0] == 0
    change_plugin(cluster, NEW)

    code, output = run(cluster, "deploy.sh", REJECT="kind: StatefulSet", **problem)

    assert code == 1
    assert "Bringing back the old version" in output
    # A pod may have started with the new one, and only drops it when told to load again
    assert len(LOADED.findall(recorded(cluster, "calls"))) == 2
    assert ("Pi Roam runs, with the old plugin" in output) is says_it_runs
    assert NEW.strip() not in recorded(cluster, "maps.json")


def test_code_that_only_partly_arrives_is_taken_back(cluster: Path) -> None:
    """Or Pi Roam would run a mix of two versions that nobody checked."""
    assert run(cluster, "deploy.sh")[0] == 0
    change_plugin(cluster, NEW)

    code, output = run(cluster, "deploy.sh", STOPS_HALFWAY="yes")

    assert code == 1
    assert "Bringing back the old version" in output
    assert NEW.strip() not in recorded(cluster, "maps.json")


def test_the_first_deploy_has_no_old_version_to_bring_back(cluster: Path) -> None:
    change_plugin(cluster, "// BROKEN\n")

    code, output = run(cluster, "deploy.sh")

    assert code == 1
    assert "no earlier version" in output


def test_a_deploy_fails_if_the_pod_never_gets_the_new_code(cluster: Path) -> None:
    assert run(cluster, "deploy.sh")[0] == 0
    change_plugin(cluster, NEW)

    code, output = run(cluster, "deploy.sh", NEVER_SYNCS="yes")

    assert code == 1
    assert "didn't get the new files" in output
    # Or the pod would get it later, without anybody checking that it loads
    assert NEW.strip() not in recorded(cluster, "maps.json")


def images(project: Path) -> dict[str, str]:
    found = {}
    for one in yaml.safe_load_all(
        recorded(project, "applied").replace("\napiVersion:", "\n---\napiVersion:")
    ):
        if one and one["kind"] in {"StatefulSet", "Deployment"}:
            for item in containers(one["spec"]["template"]["spec"]):
                found[item["name"]] = item["image"].split("@")[-1]
    return found


@pytest.mark.parametrize(
    ("env", "roam", "sandbox"),
    [
        ({}, DIGEST, DIGEST),
        ({"IMAGE_DIGEST": OTHER_DIGEST}, OTHER_DIGEST, DIGEST),
        ({"SANDBOX_IMAGE_DIGEST": OTHER_DIGEST}, DIGEST, OTHER_DIGEST),
        # The first install of the sandboxes
        ({"IMAGE_DIGEST": OTHER_DIGEST, "RUNNING_SANDBOX_IMAGE": ""},)
        + (OTHER_DIGEST,) * 2,
    ],
)
def test_a_new_image_only_restarts_the_part_it_is_for(
    cluster: Path, env: dict[str, str], roam: str, sandbox: str
) -> None:
    code, output = run(
        cluster, "deploy.sh", "--keep-secrets", SECRETS_VERSION="c" * 64, **env
    )

    assert code == 0, output
    found = images(cluster)
    assert found["roam"] == found["model"] == roam
    assert found["sandbox"] == found["manager"] == sandbox
