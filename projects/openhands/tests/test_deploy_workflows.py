"""GitHub deploys both apps to the home cluster, only from main."""

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
PROJECTS = REPO / "projects"
WORKFLOWS = REPO / ".github/workflows"
APPS = {"openhands": "openhands/infra/k3s/app", "pi_roam": "pi_roam/infra/app"}

SCRIPTS = {
    "openhands": "openhands/scripts/k3s-deploy.sh",
    "pi_roam": "pi_roam/scripts/deploy.sh",
}


def load(name: str) -> dict[str, Any]:
    workflow: dict[str, Any] = yaml.safe_load((WORKFLOWS / f"{name}.yaml").read_text())
    return workflow


def deployed_paths(name: str, setting: str = "DEPLOYED") -> list[str]:
    """What the workflow compares, to see whether the cluster needs a deploy."""
    paths: str = load(name)["env"][setting]
    return paths.split()


def is_covered(file: Path, name: str, setting: str = "DEPLOYED") -> bool:
    path = file.relative_to(REPO).as_posix()
    return any(
        path == one or path.startswith(f"{one}/")
        for one in deployed_paths(name, setting)
        if not one.startswith(":")
    )


def listed_files(settings: dict[str, Any]) -> list[str]:
    resources: list[str] = settings.get("resources", [])
    return resources + [
        entry.split("=")[-1]
        for generator in settings["configMapGenerator"]
        for entry in generator["files"]
    ]


@pytest.mark.parametrize(("name", "app"), APPS.items())
def test_every_file_on_the_cluster_starts_a_deploy(name: str, app: str) -> None:
    """A missing one would merge, and quietly never go live."""
    files = [
        (file.parent / entry).resolve()
        for file in (PROJECTS / app).rglob("kustomization.yaml")
        for entry in listed_files(yaml.safe_load(file.read_text()))
    ]
    # This also decides what is installed
    files.append(PROJECTS / SCRIPTS[name])
    if name == "openhands":  # Sent by that script
        files.extend((PROJECTS / "openhands/apps").glob("*/extension.js"))

    assert [str(file) for file in files if not is_covered(file, name)] == []


def copied_files() -> list[tuple[Path, str]]:
    """Each file that the image gets from the repository, and where it goes."""
    dockerfile = (PROJECTS / "pi_roam/image/Dockerfile").read_text()
    # Not what it writes itself, after <<
    copies = re.findall(
        r"^COPY (?!--from)(?:--\S+ )*(?!<<|--)(.+) (\S+)$",
        dockerfile.replace("\\\n", " "),
        re.MULTILINE,
    )
    # "<<EOF" is text inside the Dockerfile, not a file
    files = [
        (PROJECTS / one, target)
        for sources, target in copies
        for one in sources.split()
        if one[:2] != "<<"
    ]
    # `make image` names this folder, because it is outside `projects`
    skill = re.findall(
        r"^COPY .*--from=skill (?:--\S+ )*(\S+) (\S+)$", dockerfile, re.MULTILINE
    )
    assert skill
    folder = REPO / ".agents/skills/code-workflow/scripts"
    return files + [(folder / one, target) for one, target in skill]


def test_every_file_in_the_image_starts_a_deploy() -> None:
    files = [file for file, _ in copied_files()]

    assert len(files) > 10
    assert [str(file) for file in files if not is_covered(file, "pi_roam")] == []


def test_a_change_in_the_image_reaches_the_part_that_uses_it() -> None:
    """A part that isn't told keeps its old image, and nothing would say so."""
    only = {
        "ROAM_IMAGE": ("/opt/harness-helper", "/etc/pi/"),
        "SANDBOX_IMAGE": ("/opt/sandbox", "/etc/profile.d/"),
    }
    both = PROJECTS / "pi_roam/image"
    files = [
        *copied_files(),
        (both / "Dockerfile", "/"),
        (both / "Dockerfile.dockerignore", "/"),
    ]
    for part, other in (
        ("ROAM_IMAGE", "SANDBOX_IMAGE"),
        ("SANDBOX_IMAGE", "ROAM_IMAGE"),
    ):
        missed = [
            file.name
            for file, target in files
            if not target.startswith(only[other])
            # Only the plugin runs it
            and not (part == "SANDBOX_IMAGE" and file.name == "notion-tasks")
            and not is_covered(file, "pi_roam", part)
        ]
        assert missed == []


def parts(repo: Path, output: Path, event: str = "push") -> set[str]:
    output.write_text("")
    env = {
        "GITHUB_SHA": git(repo, "rev-parse", "HEAD"),
        "GITHUB_OUTPUT": str(output),
        "GITHUB_EVENT_NAME": event,
    }
    assert run_step(repo, "test", "changed()", app="pi_roam", **env) == 0
    return {line.removesuffix("=true") for line in output.read_text().split()}


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        ("pi_roam/plugin/worker.ts", set()),
        ("pi_roam/infra/app/code/kustomization.yaml", set()),
        ("openhands/src/harness_helper/domain/rules.py", set()),
        ("pi_roam/infra/app/roam.yaml", {"restarts"}),
        ("pi_roam/image/models.json", {"roam", "restarts"}),
        ("pi_roam/manager/src/x.py", {"sandboxes", "restarts"}),
        ("pi_roam/image/Dockerfile", {"roam", "sandboxes", "restarts"}),
    ],
)
def test_only_the_parts_that_changed_restart(
    repo: Path, tmp_path: Path, changed: str, expected: set[str]
) -> None:
    assert parts(repo, tmp_path / "output") == {"roam", "sandboxes", "restarts"}

    git(repo, "tag", "deployed-pi-roam")
    commit(repo, f"projects/{changed}")

    assert parts(repo, tmp_path / "output") == expected
    # By hand, for a new install or to repair one
    everything = {"roam", "sandboxes", "restarts"}
    assert parts(repo, tmp_path / "output", "workflow_dispatch") == everything


TAGS = {"openhands": "deployed-openhands", "pi_roam": "deployed-pi-roam"}


@pytest.mark.parametrize("name", APPS)
def test_a_deploy_that_fails_is_not_the_one_to_compare_with(name: str) -> None:
    """Part of it may run already, and a revert must replace that."""
    steps = load(name)["jobs"]["deploy"]["steps"]
    commands = [step.get("run", "") for step in steps]
    deploy = commands.index(f"./scripts/{Path(SCRIPTS[name]).name} --keep-secrets")

    assert '-X DELETE "$TAG"' in commands[deploy - 1]
    assert steps[deploy - 1]["env"]["TAG"].endswith(f"/git/refs/tags/{TAGS[name]}")


@pytest.mark.parametrize("name", APPS)
@pytest.mark.parametrize(
    ("has_tag", "can_remove", "goes_on"),
    [(True, True, True), (False, False, True), (True, False, False)],
)
def test_a_deploy_stops_if_the_last_one_cannot_be_forgotten(
    repo: Path,
    tmp_path: Path,
    name: str,
    has_tag: bool,
    can_remove: bool,
    goes_on: bool,
) -> None:
    gh = tmp_path / "bin/gh"
    gh.parent.mkdir()
    gh.write_text(f"#!/bin/bash\nexit {0 if can_remove else 1}\n")
    gh.chmod(0o755)
    if has_tag:
        git(repo, "tag", TAGS[name])
    env = {
        "PATH": f"{gh.parent}:{os.environ['PATH']}",
        "TAG": f"repos/a/b/git/refs/tags/{TAGS[name]}",
    }

    assert (run_step(repo, "deploy", "-X DELETE", name, **env) == 0) is goes_on


@pytest.mark.parametrize(
    ("answer", "waits"),
    [("echo no", False), ("echo yes", True), ("exit 1", True), ("true", True)],
    ids=["nothing restarts", "restarts", "cannot tell", "says nothing"],
)
def test_openhands_only_waits_for_agents_that_it_would_restart(
    repo: Path, answer: str, waits: bool
) -> None:
    scripts = {
        "will-restart.sh": answer,
        "wait-for-agents.sh": 'echo "$1" > waited',
    }
    (repo / "scripts").mkdir()
    for name, script in scripts.items():
        (repo / "scripts" / name).write_text(f"#!/bin/bash\n{script}\n")
        (repo / "scripts" / name).chmod(0o755)

    assert run_step(repo, "deploy", "wait-for-agents.sh") == 0
    assert (repo / "waited").exists() is waits


@pytest.mark.parametrize("job", ["test", "publish"])
def test_the_image_check_has_the_python_tools_it_needs(job: str) -> None:
    """A pull request doesn't publish, so only main would show that they are missing."""
    steps = load("pi_roam")["jobs"][job]["steps"]
    check = next(
        number
        for number, step in enumerate(steps)
        if "make check-image" in step.get("run", "")
    )

    assert "./.github/actions/be_venv" in [step.get("uses") for step in steps[:check]]


def test_a_failed_image_stops_the_deploy_but_a_missing_one_does_not() -> None:
    # `cancelled()` switches off GitHub's own check that the jobs before it passed
    condition = load("pi_roam")["jobs"]["deploy"]["if"]

    assert condition.endswith(
        "&& !cancelled() && needs.test.result == 'success' && "
        "(needs.publish.result == 'success' || needs.publish.result == 'skipped')"
    )


@pytest.mark.parametrize("name", APPS)
def test_compared_paths_exist(name: str) -> None:
    paths = [one.removeprefix(":!") for one in deployed_paths(name)]

    assert [one for one in paths if not (REPO / one).exists()] == []


@pytest.mark.parametrize("name", APPS)
def test_a_deploy_needs_passed_tests_and_main(name: str) -> None:
    job = load(name)["jobs"]["deploy"]

    assert "test" in job["needs"]
    assert job["environment"] == "production"
    assert job["if"].startswith("github.ref == 'refs/heads/main' && (")
    assert job["concurrency"]["cancel-in-progress"] is False


@pytest.mark.parametrize("name", APPS)
def test_it_waits_for_the_agents_then_deploys_and_checks(name: str) -> None:
    steps = load(name)["jobs"]["deploy"]["steps"]
    commands = "".join(f"{step.get('run', '')}\n" for step in steps)

    order = [
        "add-mask",
        "--only-download",
        "wait-for-agents.sh",
        "FETCH_HEAD",
        "--keep-secrets\n",
        "verify",
        "refs/tags/deployed-",
    ]
    places = [commands.index(one) for one in order]
    assert places == sorted(places)


def git(folder: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    done = subprocess.run(
        ["git", *identity, *args],
        cwd=folder,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def commit(folder: Path, name: str) -> str:
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(name)
    git(folder, "add", ".")
    git(folder, "commit", "-qm", name)
    return git(folder, "rev-parse", "HEAD")


def run_step(
    folder: Path, job: str, marker: str, app: str = "openhands", **env: str
) -> int:
    """Runs one real step of the workflow in another repository."""
    workflow = load(app)
    steps = workflow["jobs"][job]["steps"]
    script = next(s["run"] for s in steps if marker in s.get("run", ""))
    variables = {
        **workflow["env"],
        "GITHUB_WORKSPACE": str(folder),
    }
    return subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=folder,
        env=os.environ | variables | env,
        check=False,
    ).returncode


CHANGES = pytest.mark.parametrize(
    ("changed", "is_deployed"),
    [
        ("projects/openhands/src/x.py", True),
        ("projects/openhands/apps/task-board/test/x.js", False),
        ("README.md", False),
    ],
)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    folder = tmp_path / "repo"
    folder.mkdir()
    git(folder, "init", "-q", "-b", "main")
    git(folder, "remote", "add", "origin", ".")
    commit(folder, "first")
    return folder


def starts_a_deploy(repo: Path, output: Path) -> bool:
    output.write_text("")
    sha = git(repo, "rev-parse", "HEAD")
    env = {"GITHUB_SHA": sha, "GITHUB_OUTPUT": str(output)}
    assert run_step(repo, "test", "deploy=true", **env) == 0
    return output.read_text() == "deploy=true\n"


@CHANGES
def test_only_a_change_to_what_is_deployed_starts_a_deploy(
    repo: Path, tmp_path: Path, changed: str, is_deployed: bool
) -> None:
    git(repo, "tag", "deployed-openhands")
    commit(repo, changed)

    assert starts_a_deploy(repo, tmp_path / "output") is is_deployed


def test_a_change_that_was_not_deployed_is_not_forgotten(
    repo: Path, tmp_path: Path
) -> None:
    """Its own tests may have failed, and the fix may only touch a test."""
    git(repo, "tag", "deployed-openhands")
    commit(repo, "projects/openhands/src/x.py")
    commit(repo, "projects/openhands/tests/test_x.py")

    assert starts_a_deploy(repo, tmp_path / "output")


def test_the_first_deploy_needs_no_earlier_one(repo: Path, tmp_path: Path) -> None:
    assert starts_a_deploy(repo, tmp_path / "output")


@CHANGES
def test_an_older_deploy_never_replaces_a_newer_version(
    repo: Path, changed: str, is_deployed: bool
) -> None:
    commit(repo, changed)
    git(repo, "checkout", "-q", "--detach", "HEAD~1")

    assert run_step(repo, "deploy", "FETCH_HEAD") == (1 if is_deployed else 0)


@pytest.mark.parametrize("name", APPS)
def test_both_checks_compare_the_same_files(name: str) -> None:
    text = (WORKFLOWS / f"{name}.yaml").read_text()

    assert text.count("-- $DEPLOYED") == 2
