"""The sandboxes' part of a deploy, and the owner's two steps for them."""

import json
import os
import re
import time
from pathlib import Path
from typing import Any

import pytest
import yaml
from stand_ins import PROJECT, ROAM_ENV, recorded, run

VERSION = "c" * 64
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI"
KEYS = [f"{KEY}{letter * 43}" for letter in "abc"]
STATUS = "bin/home/.local/state/sandboxes/status.json"


def github_deploys(project: Path, **env: str) -> tuple[int, str]:
    return run(project, "deploy.sh", "--keep-secrets", SECRETS_VERSION=VERSION, **env)


def ask_for(project: Path, number: int) -> None:
    (project / "infra/app/sandbox-count").write_text(f"{number}\n")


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
    ask_for(cluster, 3)
    names = [f"sandbox-pi-{number}.jwnwilson.co.uk" for number in (1, 2, 3)]

    code, output = github_deploys(cluster, NO_RECORD=f"{names[0]} {names[2]}")

    assert code == 1
    assert [name in output for name in names] == [True, False, True]
    assert "make apply" in output
    assert changes(cluster) == []


@pytest.mark.parametrize("state", ["in_use", "cleaning", "unreachable"])
def test_stops_when_a_sandbox_it_would_remove_is_in_use(
    cluster: Path, state: str
) -> None:
    write_status(cluster, *states("free", "free", state))

    code, output = github_deploys(cluster, SANDBOXES="3")

    assert code == 1
    assert "sandbox-2" in output
    assert changes(cluster) == []


@pytest.mark.parametrize("problem", ["missing", "broken", "not listed", "old"])
def test_stops_when_it_cant_tell(cluster: Path, problem: str) -> None:
    listed = states("free", "free", "free")
    path = write_status(cluster, *(listed[:2] if problem == "not listed" else listed))
    if problem == "missing":
        path.unlink()
    if problem == "broken":
        path.write_text('{"sandboxes": [{"name": "sandbox-2", "state": "fr')
    if problem == "old":
        # The plugin writes it every 30 seconds, so it has stopped looking
        an_hour_ago = time.time() - 3600
        os.utime(path, (an_hour_ago, an_hour_ago))

    code, output = github_deploys(cluster, SANDBOXES="3")

    assert code == 1
    assert "sandbox-2" in output
    assert changes(cluster) == []


@pytest.mark.parametrize(
    "question",
    [
        "get secret preview-login",
        "get statefulset sandbox",
        "get deployment,service",
        "allocatable.memory",
        "exec",
    ],
)
def test_stops_when_the_cluster_doesnt_answer(cluster: Path, question: str) -> None:
    write_status(cluster, *states("free", "free", "free"))

    code, _ = github_deploys(cluster, SANDBOXES="3", FAILS=question)

    assert code == 1
    assert question in recorded(cluster, "calls")
    assert changes(cluster) == []


def test_stops_when_dns_doesnt_answer(cluster: Path) -> None:
    code, output = github_deploys(cluster, DIG_EXIT="9")

    assert code == 1
    assert "make apply" not in output
    assert changes(cluster) == []


def test_removes_what_a_lower_number_leaves_over(cluster: Path) -> None:
    """Also when the deploy that lowered it stopped before it had finished."""
    write_status(cluster, *states("in_use", "in_use", "free"))
    previews = "1 2 3"

    stopped, _ = github_deploys(
        cluster, SANDBOXES="3", PREVIEWS=previews, FAILS="delete "
    )
    code, output = github_deploys(cluster, SANDBOXES="2", PREVIEWS=previews)

    assert stopped == 1
    assert code == 0, output
    removed = "delete -n pi-roam --ignore-not-found deployment.apps/preview-3"
    deletes = [one for one in changes(cluster) if one.startswith("delete")]
    assert deletes == [removed] * 2


def test_waits_for_everything_that_it_deploys(cluster: Path) -> None:
    ask_for(cluster, 3)

    code, output = github_deploys(cluster)

    assert code == 0, output
    waited = re.findall(r"rollout status -n pi-roam (\S+)", recorded(cluster, "calls"))
    previews = [f"deployment/preview-{number}" for number in (1, 2, 3)]
    others = [f"deployment/{name}" for name in ("login", "hooks", "whisper")]
    sets = {"statefulset/roam", "statefulset/sandbox"}
    assert {*sets, *previews, *others} == set(waited)


@pytest.mark.parametrize(("number", "warns"), [(3, False), (4, True)])
def test_warns_when_memory_may_run_out(cluster: Path, number: int, warns: bool) -> None:
    """The node has 15.6 GB. Each sandbox may use 4 GB, and the rest needs 3.5 GB."""
    ask_for(cluster, number)

    code, output = github_deploys(cluster)

    assert code == 0, output
    assert ("Warning: " in output) is warns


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
    ask_for(cluster, 3)

    # A full deploy saves them itself, so it needs no earlier set-up
    code, output = run(cluster, script, PREVIEW_LOGIN="")

    assert code == 0, output
    for number in (1, 2, 3):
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
