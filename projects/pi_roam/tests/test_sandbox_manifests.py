"""A sandbox runs friends' agents, so it holds no secret and reaches nothing here."""

import shutil
import subprocess
from pathlib import Path

import pytest
from rendered import (
    PRIVATE_NETWORKS,
    RENDER,
    Manifest,
    container,
    containers,
    env_secrets,
    find,
    mounts,
    readers,
    render,
)

COUNT_FILE = RENDER.parents[1] / "infra/app/sandbox-count"


@pytest.fixture(scope="session")
def sandbox(manifests: list[Manifest]) -> Manifest:
    pod: Manifest = find(manifests, "StatefulSet", "sandbox")["spec"]["template"][
        "spec"
    ]
    return pod


@pytest.fixture(scope="session")
def roam(manifests: list[Manifest]) -> Manifest:
    pod: Manifest = find(manifests, "StatefulSet", "roam")["spec"]["template"]["spec"]
    return pod


def volume(pod: Manifest, name: str) -> Manifest:
    found: Manifest = next(v for v in pod["volumes"] if v["name"] == name)
    return found


@pytest.mark.parametrize("number", ["1", "3", "5", None])
def test_the_number_decides_how_many_pods(number: str | None) -> None:
    expected = int(number or COUNT_FILE.read_text())

    rendered = render(number) if number else render()

    assert find(rendered, "StatefulSet", "sandbox")["spec"]["replicas"] == expected


@pytest.mark.parametrize("number", ["0", "6", "two", "", None])
def test_refuses_other_numbers(tmp_path: Path, number: str | None) -> None:
    script = tmp_path / "scripts/render.sh"
    script.parent.mkdir()
    shutil.copy(RENDER, script)
    (tmp_path / "infra/app").mkdir(parents=True)
    # A number that is given wins, so only None reads the empty file
    (tmp_path / "infra/app/sandbox-count").write_text("" if number is None else "2")

    done = subprocess.run(
        [script, *([] if number is None else [number])],
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 1
    assert done.stdout == ""
    assert done.stderr == "The number of sandboxes must be 1 to 5.\n"


def test_a_sandbox_holds_no_server_secret(sandbox: Manifest) -> None:
    mounted = {v["secret"]["secretName"] for v in sandbox["volumes"] if "secret" in v}
    in_settings = {
        source["secretRef"]["name"]
        for item in containers(sandbox)
        for source in item.get("envFrom", [])
    }.union(*(env_secrets(item) for item in containers(sandbox)))

    assert mounted | in_settings == {"github-app", "github-app-key"}
    assert readers(sandbox, "github-app") == {"github"}
    assert readers(sandbox, "github-app-key") == {"github"}


def test_a_sandbox_has_no_kubernetes_login(sandbox: Manifest) -> None:
    assert sandbox["automountServiceAccountToken"] is False
    # The account that has rights on the cluster is Pi Roam's
    assert "serviceAccountName" not in sandbox
    assert not [v for v in sandbox["volumes"] if "projected" in v]


def test_the_agent_can_use_but_not_replace_the_publisher(sandbox: Manifest) -> None:
    read_only = {
        m["mountPath"]
        for m in container(sandbox, "sandbox")["volumeMounts"]
        if m.get("readOnly")
    }

    assert {"/run/open-pr", "/run/harness", "/run/ssh-keys"} <= read_only


def test_containers_share_only_what_they_need(sandbox: Manifest) -> None:
    """Whoever has Docker's socket reaches everything that `docker` mounts."""
    seen = {
        name: set(mounts(container(sandbox, name)).values())
        for name in ("sandbox", "docker", "github")
    }

    assert seen["sandbox"] & seen["docker"] == {
        ("state", "home"),
        ("docker-socket", None),
    }
    assert seen["sandbox"] & seen["github"] == {("open-pr", None), ("harness", None)}
    assert not seen["docker"] & seen["github"]
    # The whole `state` volume would add the SSH server's key
    assert seen["docker"] == {
        ("docker", None),
        ("docker-home", None),
        ("state", "home"),
        ("docker-socket", None),
        ("docker-ids", "passwd"),
        ("docker-ids", "group"),
        ("docker-ids", "subid"),
    }
    # Or Compose, which passes on the paths it is given, would mount empty folders
    for name in ("sandbox", "docker"):
        assert mounts(container(sandbox, name))["/home/pi"] == ("state", "home")


def test_containers_share_no_processes(sandbox: Manifest) -> None:
    assert "shareProcessNamespace" not in sandbox


def test_is_as_locked_down_as_pi_roam(sandbox: Manifest, roam: Manifest) -> None:
    assert sandbox["initContainers"] == [container(roam, "guard")]
    for field in ("image", "args", "env", "securityContext"):
        theirs, ours = container(sandbox, "docker"), container(roam, "docker")
        assert theirs[field] == ours[field]
    for name, like in (("sandbox", "roam"), ("github", "github-token")):
        context = container(sandbox, name)["securityContext"]
        assert context == container(roam, like)["securityContext"]


def test_keeps_the_images_init(sandbox: Manifest) -> None:
    # `command` would replace it, and stopped Git helpers would pile up
    for name in ("sandbox", "github"):
        assert "command" not in container(sandbox, name)


def test_only_pi_roam_reaches_ssh(manifests: list[Manifest]) -> None:
    policy = find(manifests, "NetworkPolicy", "sandbox")["spec"]

    assert policy["podSelector"] == {"matchLabels": {"app": "sandbox"}}
    assert policy["policyTypes"] == ["Ingress", "Egress"]
    ssh, preview = policy["ingress"]
    assert ssh == {
        "from": [{"podSelector": {"matchLabels": {"app": "roam"}}}],
        "ports": [{"port": 2222, "protocol": "TCP"}],
    }
    # test_previews.py checks who may open it
    assert preview["ports"] == [{"port": 8101, "protocol": "TCP"}]


def test_no_other_policy_opens_a_sandbox(manifests: list[Manifest]) -> None:
    """What policies allow adds up. One that also has conditions of another kind
    counts too, because it might match."""
    pod = find(manifests, "StatefulSet", "sandbox")["spec"]["template"]["metadata"]
    # Kubernetes adds the second one
    labels = pod["labels"] | {"statefulset.kubernetes.io/pod-name": "sandbox-0"}

    assert {
        m["metadata"]["name"]
        for m in manifests
        if m["kind"] == "NetworkPolicy"
        and m["spec"]["podSelector"].get("matchLabels", {}).items() <= labels.items()
    } == {"deny-by-default", "sandbox"}


def test_sandboxes_reach_only_dns_and_the_internet(manifests: list[Manifest]) -> None:
    dns, internet = find(manifests, "NetworkPolicy", "sandbox")["spec"]["egress"]
    roams_dns = find(manifests, "NetworkPolicy", "roam")["spec"]["egress"][0]

    assert dns == roams_dns
    (destination,) = internet["to"]
    assert destination["ipBlock"]["cidr"] == "0.0.0.0/0"
    assert set(destination["ipBlock"]["except"]) == PRIVATE_NETWORKS


def test_pi_roam_gets_one_new_exit(manifests: list[Manifest]) -> None:
    # test_manifests.py checks the other four
    *_, sandboxes, _ = find(manifests, "NetworkPolicy", "roam")["spec"]["egress"]

    assert sandboxes == {
        "to": [{"podSelector": {"matchLabels": {"app": "sandbox"}}}],
        "ports": [{"port": 2222, "protocol": "TCP"}],
    }


def test_a_cleaned_sandbox_keeps_its_host_key(sandbox: Manifest) -> None:
    # Cleaning empties the home folder, and an emptyDir goes with the pod
    assert mounts(container(sandbox, "sandbox"))["/var/lib/sandbox-ssh"] == (
        "state",
        "ssh",
    )


def test_memory_and_disk_are_limited(sandbox: Manifest) -> None:
    limits = {
        c["name"]: c["resources"]["limits"]["memory"] for c in sandbox["containers"]
    }

    assert limits == {"sandbox": "4Gi", "docker": "1536Mi", "github": "512Mi"}
    data, _ = mounts(container(sandbox, "github"))["/data"]
    assert volume(sandbox, data)["emptyDir"] == {"sizeLimit": "4Gi"}
    # Or one big file there would fill the node's disk, which every pod shares
    temporary, _ = mounts(container(sandbox, "sandbox"))["/tmp"]
    assert volume(sandbox, temporary)["emptyDir"] == {"sizeLimit": "10Gi"}
