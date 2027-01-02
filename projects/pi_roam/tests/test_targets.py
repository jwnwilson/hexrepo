"""The same manifests and scripts serve every cluster, and only its own settings
decide which one. A mistake here could change the wrong cluster."""

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from rendered import PRIVATE_NETWORKS, Manifest, container, find, render
from stand_ins import KUBE, PROJECT, ROAM_ENV, recorded, run, write_env

from harness.settings import APP_KEY_FILE

EXAMPLE = KUBE / "targets/example"
DOMAIN = "agents-1.example.org"
ENV = {
    **ROAM_ENV,
    "UI_HOST": f"roam.{DOMAIN}",
    "GITHUB_REPOSITORIES": "shop.api",
}


@pytest.fixture
def folder(cluster: Path) -> Iterator[Path]:
    """Another cluster's folder, outside the copy of the repo in `cluster`."""
    with tempfile.TemporaryDirectory() as clusters:
        made = Path(clusters) / "acme"
        shutil.copytree(EXAMPLE, made)
        write_env(made / ".env.roam", ENV)
        (made / APP_KEY_FILE).write_text("key")
        yield made


def change(folder: Path, old: str, new: str) -> None:
    path = folder / "target.env"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def read(target: str | Path, *names: str, **env: str) -> tuple[int, str]:
    done = subprocess.run(
        [KUBE / "scripts/on-target.sh", "printenv", *names],
        env={"PATH": "/usr/bin:/bin", "HOME": "/nowhere", "TARGET": str(target), **env},
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout + done.stderr


def test_another_target_has_nothing_of_home() -> None:
    text = yaml.safe_dump_all(render(target="example"))
    home = dict(
        line.split("=", 1)
        for line in (KUBE / "targets/home/target.env").read_text().splitlines()
        if line and not line.startswith("#")
    )

    for name in ("DOMAIN", "AGENT_NODE", "REPOSITORY"):
        assert home[name] not in text, name
    assert "TARGET_DOMAIN" not in text


def test_another_target_has_its_own_settings() -> None:
    manifests = render(target="example")

    def env(kind: str, name: str, item: str) -> dict[str, str]:
        pod: Manifest = find(manifests, kind, name)["spec"]["template"]["spec"]
        assert pod.get("nodeSelector", {}) in (
            {},
            {"kubernetes.io/hostname": "factory-01"},
        )
        return {one["name"]: one["value"] for one in container(pod, item)["env"]}

    assert env("StatefulSet", "sandbox", "sandbox") == {"PREVIEW_DOMAIN": DOMAIN}
    publisher = env("StatefulSet", "sandbox", "github")
    assert publisher["GITHUB_REPOSITORY"] == "example-org/shop.api"
    roam = env("StatefulSet", "roam", "roam")
    assert roam["PREVIEW_DOMAIN"] == DOMAIN
    # It has no OpenHands, whose service merges what was approved
    assert roam["MERGES_APPROVED"] == "false"
    assert env("Deployment", "sandbox-manager", "manager")["NODE_MEMORY_GB"] == "31.2"
    hosts = {m["spec"]["rules"][0]["host"] for m in manifests if m["kind"] == "Ingress"}
    previews = {f"sandbox-pi-{number}.{DOMAIN}" for number in range(1, 6)}
    assert hosts == previews | {f"roam.{DOMAIN}"}


def test_deploys_to_the_targets_own_cluster_with_its_own_settings(
    cluster: Path, folder: Path
) -> None:
    # Home's are there too, and must not be read
    (cluster / ".env.roam").write_text("")

    code, output = run(cluster, "deploy.sh", TARGET=str(folder))

    assert code == 0, output
    assert f"https://roam.{DOMAIN}" in output
    assert f"https://sandbox-pi-5.{DOMAIN}/oauth2/callback" in output
    logins = set(recorded(cluster, "logins").splitlines())
    assert logins == {str(folder.resolve() / "kubeconfig.yaml")}


def test_home_keeps_the_login_you_use(cluster: Path) -> None:
    run(cluster, "deploy.sh", KUBECONFIG="/mine")

    assert set(recorded(cluster, "logins").splitlines()) == {"/mine"}


@pytest.mark.parametrize(
    ("nodes", "setting", "blocked"),
    [
        ("InternalIP 10.0.0.7\nHostname one", "", set()),
        ("InternalIP 203.0.113.7", "", {"203.0.113.7/32"}),
        (
            "InternalIP 10.0.0.7\nExternalIP 203.0.113.7\nInternalIP 2001:db8::1",
            "198.51.100.1 198.51.100.2",
            {"203.0.113.7/32", "198.51.100.1/32", "198.51.100.2/32"},
        ),
    ],
    ids=["private", "public", "both"],
)
def test_no_agent_reaches_a_nodes_public_address(
    cluster: Path, folder: Path, nodes: str, setting: str, blocked: set[str]
) -> None:
    with (folder / "target.env").open("a") as file:
        file.write(f'BLOCKED_ADDRESSES="{setting}"\n')

    code, output = run(cluster, "deploy.sh", TARGET=str(folder), NODES=nodes)

    assert code == 0, output
    text = recorded(cluster, "applied").replace("\napiVersion:", "\n---\napiVersion:")
    rules = [
        to["ipBlock"]
        for one in yaml.safe_load_all(text)
        if one and one["kind"] == "NetworkPolicy"
        for rule in one["spec"].get("egress", [])
        for to in rule["to"]
        if to.get("ipBlock", {}).get("cidr") == "0.0.0.0/0"
    ]
    assert len(rules) == 8  # Pi Roam, its login, the sandboxes and five previews
    for rule in rules:
        assert set(rule["except"]) == PRIVATE_NETWORKS | blocked


@pytest.mark.parametrize("env", [{"NODES": ""}, {"FAILS": "get nodes"}])
def test_changes_nothing_without_the_nodes_addresses(
    cluster: Path, env: dict[str, str]
) -> None:
    code, _ = run(cluster, "deploy.sh", **env)

    assert code == 1
    assert "apply" not in recorded(cluster, "calls")


@pytest.mark.parametrize("repositories", ["other,shop.api", "shopXapi"])
def test_tasks_and_sandboxes_must_use_the_same_repository(
    cluster: Path, folder: Path, repositories: str
) -> None:
    write_env(folder / ".env.roam", {**ENV, "GITHUB_REPOSITORIES": repositories})

    code, output = run(cluster, "deploy.sh", TARGET=str(folder))

    assert code == 1
    assert "GITHUB_REPOSITORIES" in output
    assert recorded(cluster, "calls") == ""


def test_setup_asks_for_a_targets_own_accounts(cluster: Path, folder: Path) -> None:
    (folder / ".env.roam").unlink()

    code, output = run(cluster, "setup.sh", TARGET=str(folder))

    assert code == 0, output
    text = (folder / ".env.roam").read_text()
    assert f"UI_HOST=roam.{DOMAIN}\n" in text
    assert "GITHUB_REPOSITORIES=shop.api\n" in text
    assert "AUTH0_DOMAIN=\n" in text
    assert "value-" not in text  # Nothing of home's
    assert (folder / ".env.roam").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("DOMAIN=agents-1.example.org", "DOMAIN=$(id)", "DOMAIN"),
        ("DOMAIN=agents-1.example.org", "DOMAIN=a.b/;x", "DOMAIN"),
        ("AGENT_NODE=factory-01", "", "no AGENT_NODE"),
        ("APPS=pi_roam", "APPS=pi_roam\nPATH=/tmp", "PATH"),
        ("APPS=pi_roam", "rm -rf x", "isn't a setting"),
    ],
)
def test_refuses_settings_it_cant_use(
    folder: Path, old: str, new: str, problem: str
) -> None:
    change(folder, old, new)

    # From the caller, which must not fill a gap
    code, output = read(folder, "DOMAIN", AGENT_NODE="desktop-worker-01")

    assert code == 1
    assert problem in output
    assert "$(id)" not in output


@pytest.mark.parametrize(
    "target", ["", "acme", "../x", "/nowhere", str(KUBE / "infra")]
)
def test_refuses_a_target_that_could_be_another(target: str) -> None:
    """A typo must never mean home, and a folder in this repo would be public."""
    code, output = read(target, "DOMAIN")

    assert code == 1
    assert "jwnwilson.co.uk" not in output


def test_finds_a_folder_in_your_home_folder(folder: Path) -> None:
    code, output = read("~/acme", "TARGET_FOLDER", HOME=str(folder.parent))

    assert (code, output) == (0, f"{folder.resolve()}\n")


def test_refuses_another_checkout_of_this_repo(tmp_path: Path) -> None:
    """A worktree is often inside one, whose files are as public."""
    main, tree = tmp_path / "main", tmp_path / "tree"
    git = ["git", "-c", "user.name=a", "-c", "user.email=a@example.com"]
    subprocess.run([*git, "init", "-q", main], check=True)
    commit = ["commit", "-q", "--allow-empty", "-m", "First"]
    subprocess.run([*git, *commit], cwd=main, check=True)
    subprocess.run([*git, "worktree", "add", "-q", tree], cwd=main, check=True)
    for folder in ("scripts", "targets"):
        shutil.copytree(KUBE / folder, tree / "projects/raspberry_kube" / folder)
    shutil.copytree(EXAMPLE, main / "clusters/acme")

    done = subprocess.run(
        [tree / "projects/raspberry_kube/scripts/on-target.sh", "true"],
        env={**os.environ, "TARGET": str(main / "clusters/acme")},
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 1
    assert "public" in done.stderr


def test_the_example_keeps_nothing_private_in_this_repo(cluster: Path) -> None:
    code, _ = run(cluster, "setup.sh", TARGET="example")

    assert code != 0
    example = cluster.parent / "raspberry_kube/targets/example"
    assert not (example / ".env.roam").exists()


def test_make_uses_the_targets_image(folder: Path) -> None:
    change(folder, "ghcr.io/jwnwilson/pi-roam", "ghcr.io/acme-org/pi-roam")

    def image(target: str) -> str:
        command = ["make", "-n", "image", f"TARGET={target}"]
        done = subprocess.run(
            command, cwd=PROJECT, capture_output=True, text=True, check=False
        )
        return done.stdout

    assert "-t ghcr.io/acme-org/pi-roam:" in image(str(folder))
    assert "docker build" not in image("/nowhere")
