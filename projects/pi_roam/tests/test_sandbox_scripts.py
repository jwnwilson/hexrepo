"""The sandboxes' part of a deploy, and the owner's two steps for them."""

import json
import os
import re
import time
from pathlib import Path
from typing import Any

import pytest
import yaml
from stand_ins import PROJECT, ROAM_ENV, recorded, run, stand_in

VERSION = "c" * 64
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI"
KEYS = [f"{KEY}{letter * 43}" for letter in "abc"]
STATUS = "bin/home/.local/state/sandboxes/status.json"


def github_deploys(project: Path, **env: str) -> tuple[int, str]:
    return run(project, "deploy.sh", "--keep-secrets", SECRETS_VERSION=VERSION, **env)


def ask_for(project: Path, number: int) -> None:
    (project / "infra/app/sandbox-defaults").write_text(f"{number} 4 4\n")


def write_status(project: Path, *sandboxes: dict[str, Any]) -> Path:
    path = project / STATUS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"sandboxes": sandboxes}))
    return path


def states(*names: str) -> list[dict[str, Any]]:
    return [
        {"name": f"sandbox-{number}", "state": state, "publicKey": None}
        for number, state in enumerate(names)
    ]


def applied(project: Path) -> list[dict[str, Any]]:
    # Each call's manifests start without a separator
    text = recorded(project, "applied").replace("\napiVersion:", "\n---\napiVersion:")
    return [one for one in yaml.safe_load_all(text) if one]


def changes(project: Path) -> list[str]:
    return re.findall(r"^(?:apply|delete) .*", recorded(project, "calls"), re.MULTILINE)


def test_stops_before_changing_anything_without_the_previews_settings(
    cluster: Path,
) -> None:
    code, output = github_deploys(cluster, PREVIEW_LOGIN="")

    assert code == 1
    assert "Run 'make sandbox-setup' first." in output
    assert changes(cluster) == []


def test_stops_before_changing_anything_without_the_dns_records(cluster: Path) -> None:
    names = [f"sandbox-pi-{number}.jwnwilson.co.uk" for number in (1, 2, 3)]

    code, output = github_deploys(cluster, NO_RECORD=f"{names[0]} {names[2]}")

    assert code == 1
    assert [name in output for name in names] == [True, False, True]
    assert "make apply" in output
    assert changes(cluster) == []


@pytest.mark.parametrize(
    "question",
    [
        "get secret preview-login",
        "get configmap sandbox-settings",
        "allocatable.memory",
    ],
)
def test_stops_when_the_cluster_doesnt_answer(cluster: Path, question: str) -> None:
    code, _ = github_deploys(cluster, FAILS=question)

    assert code == 1
    assert question in recorded(cluster, "calls")
    assert changes(cluster) == []


def test_stops_when_dns_doesnt_answer(cluster: Path) -> None:
    code, output = github_deploys(cluster, DIG_EXIT="9")

    assert code == 1
    assert "make apply" not in output
    assert changes(cluster) == []


def sandbox_set(project: Path) -> tuple[int, dict[str, str]]:
    (found,) = [
        one["spec"]
        for one in applied(project)
        if (one["kind"], one["metadata"]["name"]) == ("StatefulSet", "sandbox")
    ]
    (agents,) = [
        one
        for one in found["template"]["spec"]["containers"]
        if one["name"] == "sandbox"
    ]
    return found["replicas"], agents["resources"]["limits"]


def test_a_deploy_keeps_what_the_owner_chose(cluster: Path) -> None:
    code, output = github_deploys(cluster, SETTINGS="sandbox-settings 3 6 2")

    assert code == 0, output
    assert sandbox_set(cluster) == (3, {"memory": "6Gi", "cpu": "2"})
    assert "create configmap sandbox-settings" not in recorded(cluster, "calls")


def test_the_first_deploy_saves_the_repos_settings(cluster: Path) -> None:
    code, output = github_deploys(cluster)

    assert code == 0, output
    assert sandbox_set(cluster) == (2, {"memory": "4Gi", "cpu": "4"})
    assert (
        "create configmap sandbox-settings -n pi-roam --from-literal=number=2"
        " --from-literal=memoryGb=4 --from-literal=cpus=4"
    ) in recorded(cluster, "calls")


@pytest.mark.parametrize("values", ["", " 9 4 4", " 2 4", " 2 4 4 4"])
def test_stops_when_the_saved_settings_are_wrong(cluster: Path, values: str) -> None:
    """The repo's might remove a sandbox that is in use."""
    code, output = github_deploys(cluster, SETTINGS=f"sandbox-settings{values}")

    assert code == 1
    assert "settings are wrong" in output
    assert changes(cluster) == []


def test_restarts_only_the_sandboxes_that_are_out_of_date(cluster: Path) -> None:
    ask_for(cluster, 3)

    code, output = github_deploys(cluster, OLD="sandbox-0 sandbox-2")

    assert code == 0, output
    restarted = [one.split()[2] for one in changes(cluster) if "delete pod" in one]
    assert restarted == ["sandbox-0", "sandbox-2"]


@pytest.mark.parametrize(
    ("env", "said"),
    [
        ({"READY": "False"}, "sandbox-0 didn't start"),
        # Kubernetes hasn't seen the change yet
        ({"SANDBOX_SET": "3 2 sandbox-old"}, "didn't say which version"),
        ({"FAILS": "get pod sandbox-1"}, "No answer"),
        ({"FAILS": "delete pod", "OLD": "sandbox-1"}, "No answer"),
    ],
)
def test_never_says_deployed_when_a_sandbox_isnt(
    cluster: Path, env: dict[str, str], said: str
) -> None:
    code, output = github_deploys(cluster, **env)

    assert code == 1
    assert said in output
    assert "Deployed." not in output


def test_doesnt_wait_for_a_sandbox_that_the_owner_switches_off(cluster: Path) -> None:
    ask_for(cluster, 2)
    # It goes while the deploy waits for it
    stand_in(cluster, "sleep", f"echo 1 4 4 > {cluster}/infra/app/sandbox-defaults")

    code, output = github_deploys(cluster, NEVER_READY="sandbox-1")

    assert code == 0, output


def test_waits_for_everything_that_it_deploys(cluster: Path) -> None:
    code, output = github_deploys(cluster)

    assert code == 0, output
    waited = re.findall(r"rollout status -n pi-roam (\S+)", recorded(cluster, "calls"))
    previews = [f"deployment/preview-{number}" for number in range(1, 6)]
    names = ("login", "hooks", "whisper", "sandbox-manager")
    others = [f"deployment/{name}" for name in names]
    assert {"statefulset/roam", *previews, *others} == set(waited)


@pytest.mark.parametrize(("number", "warns"), [(2, False), (3, True)])
def test_warns_when_memory_may_run_out(cluster: Path, number: int, warns: bool) -> None:
    """The node has 15.6 GB. Each sandbox may use 6 GB, and the rest needs 3.5 GB."""
    ask_for(cluster, number)

    code, output = github_deploys(cluster)

    assert code == 0, output
    assert ("Warning: " in output) is warns


def test_a_first_install_has_no_sandboxes_to_prepare(cluster: Path) -> None:
    code, output = run(cluster, "deploy.sh", SANDBOX_EXISTS="")

    assert code == 0, output
    assert "patch statefulset" not in recorded(cluster, "calls")


def test_keeps_the_sandboxes_keys(cluster: Path) -> None:
    code, output = run(cluster, "deploy.sh")

    assert code == 0, output
    names = [(one["kind"], one["metadata"]["name"]) for one in applied(cluster)]
    assert ("StatefulSet", "sandbox") in names
    assert ("ConfigMap", "sandbox-keys") not in names
    assert "sandbox-keys" not in recorded(cluster, "calls")


@pytest.mark.parametrize("script", ["sandbox-setup.sh", "deploy.sh"])
def test_the_previews_settings_are_saved_without_showing_them(
    cluster: Path, script: str
) -> None:
    # A full deploy saves them itself, so it needs no earlier set-up
    code, output = run(cluster, script, PREVIEW_LOGIN="")

    assert code == 0, output
    for number in range(1, 6):
        address = f"https://sandbox-pi-{number}.jwnwilson.co.uk/oauth2/callback"
        assert address in output
    saved = applied(cluster)
    (login,) = [one for one in saved if one["metadata"]["name"] == "preview-login"]
    assert set(login["data"]) == {
        "OAUTH2_PROXY_OIDC_ISSUER_URL",
        "OAUTH2_PROXY_CLIENT_ID",
        "OAUTH2_PROXY_CLIENT_SECRET",
        "OAUTH2_PROXY_COOKIE_SECRET",
    }
    shown = output + recorded(cluster, "calls")
    private = {"AUTH0_DOMAIN", "OAUTH2_PROXY_CLIENT_ID", "ANTHROPIC_API_KEY"}
    private |= {"OAUTH2_PROXY_CLIENT_SECRET", "OAUTH2_PROXY_COOKIE_SECRET"}
    values = [ROAM_ENV[name] for name in private] + list(login["data"].values())
    assert [value for value in values if value in shown] == []
    if script == "sandbox-setup.sh":
        assert saved == [login]


def test_saves_each_sandboxs_own_key(cluster: Path) -> None:
    ask_for(cluster, 3)
    first, second, third = states("free", "in_use", "free")
    write_status(
        cluster,
        # Pi Roam may add a comment
        first | {"publicKey": f"{KEYS[0]} pi-roam"},
        second | {"publicKey": KEYS[1]},
        third,
    )

    code, output = run(cluster, "sandbox-key.sh")

    assert code == 0, output
    (saved,) = applied(cluster)
    assert (saved["kind"], saved["metadata"]["name"]) == ("ConfigMap", "sandbox-keys")
    assert saved["metadata"]["namespace"] == "pi-roam"
    assert saved["data"] == {"sandbox-0": KEYS[0], "sandbox-1": KEYS[1]}
    assert "sandbox-2" in output


def test_keeps_the_key_of_a_sandbox_that_is_off(cluster: Path) -> None:
    ask_for(cluster, 1)
    first, second = states("free", "unreachable")
    write_status(
        cluster, first | {"publicKey": KEYS[0]}, second | {"publicKey": KEYS[1]}
    )

    code, output = run(cluster, "sandbox-key.sh")

    assert code == 0, output
    (saved,) = applied(cluster)
    assert saved["data"] == {"sandbox-0": KEYS[0], "sandbox-1": KEYS[1]}


@pytest.mark.parametrize(
    "key",
    [
        f"{KEYS[1]}\n{KEYS[2]}",
        f'command="sh" {KEYS[1]}',
        "-----BEGIN OPENSSH PRIVATE KEY-----",
        KEYS[1][:-1],
    ],
    ids=["two lines", "options", "private", "cut short"],
)
def test_refuses_anything_that_isnt_one_public_key(cluster: Path, key: str) -> None:
    good, bad = states("free", "free")
    write_status(cluster, good | {"publicKey": KEYS[0]}, bad | {"publicKey": key})

    code, output = run(cluster, "sandbox-key.sh")

    assert code == 1
    assert "sandbox-1" in output
    assert key not in output
    assert changes(cluster) == []


def test_saves_no_keys_when_there_are_none(cluster: Path) -> None:
    """Or it would replace the ones that work."""
    write_status(cluster)

    code, _ = run(cluster, "sandbox-key.sh")

    assert code == 1
    assert changes(cluster) == []


@pytest.mark.parametrize("problem", ["missing", "broken", "old"])
def test_saves_no_keys_when_pi_roam_doesnt_say(cluster: Path, problem: str) -> None:
    (one,) = states("free")
    path = write_status(cluster, one | {"publicKey": KEYS[0]})
    if problem == "missing":
        path.unlink()
    if problem == "broken":
        path.write_text('{"sandboxes": [{"name": "sandbox-0", "state": "fr')
    if problem == "old":
        # The plugin writes it every 30 seconds, so it has stopped looking
        an_hour_ago = time.time() - 3600
        os.utime(path, (an_hour_ago, an_hour_ago))

    code, _ = run(cluster, "sandbox-key.sh")

    assert code == 1
    assert changes(cluster) == []


def test_every_script_of_the_deploy_starts_one() -> None:
    """A change to one of them alone would merge, and quietly never go live."""
    workflow = PROJECT.parents[1] / ".github/workflows/pi_roam.yaml"
    deployed = yaml.safe_load(workflow.read_text())["env"]["DEPLOYED"].split()
    # GitHub's deploy never saves settings, so it doesn't run this one
    found, waiting = {"sandbox-setup.sh"}, {"deploy.sh"}
    while waiting:
        script = waiting.pop()
        found.add(script)
        text = (PROJECT / "scripts" / script).read_text()
        # Not those of OpenHands, which only check and look up
        waiting |= set(re.findall(r"(?<!\.)\./scripts/([\w-]+\.sh)", text)) - found

    assert "render.sh" in found
    missing = {f"projects/pi_roam/scripts/{one}" for one in found} - set(deployed)
    assert missing == {"projects/pi_roam/scripts/sandbox-setup.sh"}
