"""The image is public, so it must hold no keys, and it runs an agent."""

import json
import re
from pathlib import Path

import pytest

IMAGE = Path(__file__).resolve().parents[1] / "image"
DOCKERFILE = (IMAGE / "Dockerfile").read_text()


def last_line(instruction: str) -> str:
    lines = [line for line in DOCKERFILE.splitlines() if line.startswith(instruction)]
    return lines[-1].removeprefix(f"{instruction} ")


def test_source_images_are_pinned() -> None:
    # `skill` is a folder of this repo, which `make image` names
    sources = re.findall(
        r"^FROM (\S+)|--from=(?!skill )(\S+)", DOCKERFILE, re.MULTILINE
    )

    assert sources
    for source in ("".join(pair) for pair in sources):
        assert re.fullmatch(r"\S+:[\w.-]+@sha256:[0-9a-f]{64}", source), source


def test_other_peoples_code_is_pinned() -> None:
    # A plugin runs with all of Pi Roam's access, and a branch or tag can change
    sources = re.findall(r"^ADD ([^\\\n]+)", DOCKERFILE, re.MULTILINE)
    code = r"https://github\.com/\S+\.git#[0-9a-f]{40}(:[\w/]+)? "
    # The model, by its content
    model = (
        r"--chmod=644 --checksum=sha256:[0-9a-f]{64} "
        r"https://huggingface\.co/\S+/resolve/[0-9a-f]{40}/\S+ /opt/whisper-model/"
    )

    assert len(sources) == len(re.findall(r"^ADD ", DOCKERFILE, re.MULTILINE)) > 0
    for source in sources:
        assert re.fullmatch(f"{code}|{model}", source), source


def test_one_authors_plugins_match_the_code_they_share() -> None:
    # They import from a folder beside them, which the image gets in a step of its own
    commits = re.findall(r"rcarmo/pi-roam-plugins\.git#(\w+):(\S+) ", DOCKERFILE)
    listed = json.loads((IMAGE / "rcarmo/package.json").read_text())["chord"]["plugins"]

    assert {folder for _, folder in commits} == {*listed, "shared"}
    assert len({commit for commit, _ in commits}) == 1


@pytest.mark.parametrize(
    ("name", "folder"),
    [
        ("pi-roam-plugins", ":automations"),
        ("@andornaut/pi-roam-whisper-dictation", ""),
    ],
)
def test_tests_the_plugins_that_the_image_has(name: str, folder: str) -> None:
    package = json.loads((IMAGE.parent / "plugin/package.json").read_text())
    tested = package["devDependencies"][name].rsplit("/", 1)[-1]

    assert f"/{name.split('/')[-1]}.git#{tested}{folder} " in DOCKERFILE


def test_agents_get_no_tool_to_redirect_the_microphone() -> None:
    assert "rm /opt/pi-plugins/whisper-dictation/worker.ts" in DOCKERFILE


def test_tests_the_same_plugins_and_packages_as_in_the_image() -> None:
    tested = json.loads((IMAGE.parent / "plugin/package.json").read_text())
    versions = tested["devDependencies"] | tested["dependencies"]
    commit = versions["rcarmo-plugins"].rsplit("/", 1)[-1]
    packages = json.loads((IMAGE / "rcarmo/package.json").read_text())["dependencies"]

    assert f"/pi-roam-plugins.git#{commit}:shared " in DOCKERFILE
    assert packages.items() <= versions.items()


def test_installs_the_official_package() -> None:
    # The package called plain "pi-roam" is somebody else's
    assert re.search(
        r"npm install -g @earendil-works/pi-roam@\d+\.\d+\.\d+ ", DOCKERFILE
    )


def test_runs_as_a_named_ordinary_user() -> None:
    # Pi Roam doesn't start if its user has no name
    assert "useradd -u 10001" in DOCKERFILE
    assert last_line("USER") == "10001:10001"


def test_starts_through_an_init() -> None:
    # `pi-roam login` and `status` fail when the server is process number 1
    assert json.loads(last_line("ENTRYPOINT")) == ["tini", "--"]


def test_holds_no_key() -> None:
    providers = json.loads((IMAGE / "models.json").read_text())["providers"]

    assert providers
    for provider in providers.values():
        assert provider["apiKey"].startswith("!cat /etc/roam-key/")


def test_holds_no_ssh_host_key() -> None:
    # Installing the SSH server makes some, and anybody can download the image
    (install,) = [
        step
        for step in re.split(r"^(?=[A-Z]+ )", DOCKERFILE, flags=re.MULTILINE)
        if "openssh-server" in step
    ]

    # In the same step, or an earlier layer would still have them
    assert "rm -f /etc/ssh/ssh_host_*" in install


def test_build_only_sees_the_files_it_needs() -> None:
    # The build starts from projects/, which also holds private settings
    lines = (IMAGE / "Dockerfile.dockerignore").read_text().split()

    assert lines[0] == "*"
    assert all(line.startswith("!") for line in lines[1:])
    assert not re.search(r"env|pem|tfstate|\*", "".join(lines[1:]))


def test_every_plugin_file_is_in_the_image() -> None:
    # A forgotten one stops Pi Roam from starting
    folder = IMAGE.parent / "plugin"
    needed = {
        path.name
        for path in folder.iterdir()
        # Not the types of a file that the build copies, which only the checks need
        if path.suffix in {".ts", ".tsx", ".css"} and ".d.ts" not in path.name
    } | {"plugin.json"}
    for text in (DOCKERFILE, (IMAGE / "Dockerfile.dockerignore").read_text()):
        assert needed <= set(re.findall(r"pi_roam/plugin/([\w.-]+)", text))
