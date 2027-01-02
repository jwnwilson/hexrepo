"""A restart must not wait for a download, or need one to work."""

import hashlib
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

OPENHANDS = Path(__file__).resolve().parents[1]
SCRIPTS = OPENHANDS / "scripts"
INSTALL = OPENHANDS / "infra/k3s/app/install-kubectl.sh"
RIGHT = "the real kubectl"
NODE = {"kubernetes.io/hostname": "desktop-worker-01"}


def executable(path: Path, script: str) -> None:
    path.write_text(f"#!/bin/bash\n{script}\n")
    path.chmod(0o755)


@pytest.fixture
def install(tmp_path: Path) -> Path:
    """The real script, for a made-up download. Run it with `start`."""
    checksum = hashlib.sha256(RIGHT.encode()).hexdigest()
    script = re.sub(
        r"^CHECKSUM=.*$",
        f"CHECKSUM={checksum}",
        INSTALL.read_text(),
        flags=re.MULTILINE,
    )
    (tmp_path / "install.sh").write_text(script)
    for name in ("bin", "pod", "saved"):
        (tmp_path / name).mkdir()
    return tmp_path


def start(folder: Path, answer: str | None) -> int:
    """What a new pod does. `answer` is what the internet sends, if it works."""
    download = f"printf %s '{answer}' > \"$5\"" if answer else "exit 1"
    executable(folder / "bin/wget", f'echo x >> "{folder}/downloads"\n{download}')
    done = subprocess.run(
        ["sh", folder / "install.sh", folder / "pod", folder / "saved"],
        env={"PATH": f"{folder / 'bin'}:/usr/bin:/bin:/sbin:/usr/sbin"},
        capture_output=True,
        check=False,
    )
    return done.returncode


def test_a_restart_needs_no_internet_for_kubectl(install: Path) -> None:
    assert start(install, RIGHT) == 0
    (install / "pod/kubectl").unlink()  # A new pod starts empty

    assert start(install, None) == 0
    assert (install / "pod/kubectl").read_text() == RIGHT
    assert (install / "pod/kubectl").stat().st_mode & 0o777 == 0o755
    assert (install / "downloads").read_text().count("x") == 1


def test_a_changed_kubectl_is_replaced_and_never_used(install: Path) -> None:
    (install / "saved/kubectl").write_text("another program")

    assert start(install, None) != 0
    assert not (install / "pod/kubectl").exists()
    assert start(install, RIGHT) == 0
    assert (install / "pod/kubectl").read_text() == RIGHT
    assert (install / "saved/kubectl").read_text() == RIGHT


def test_a_wrong_download_is_refused(install: Path) -> None:
    assert start(install, "not kubectl") != 0
    assert not (install / "pod/kubectl").exists()
    assert not (install / "saved/kubectl").exists()


def test_kubectl_still_installs_when_it_cannot_be_saved(install: Path) -> None:
    (install / "saved").rmdir()

    assert start(install, RIGHT) == 0
    assert (install / "pod/kubectl").read_text() == RIGHT


def workload(name: str, *images: str, **spec: Any) -> dict[str, Any]:
    first, *others = [{"name": f"c{n}", "image": i} for n, i in enumerate(images)]
    pod = {"initContainers": [first], "containers": others, **spec}
    return {
        "kind": "Deployment",
        "metadata": {"name": name},
        "spec": {"template": {"spec": pod}},
    }


@pytest.fixture
def pulls(tmp_path: Path) -> Path:
    executable(
        tmp_path / "kubectl",
        f"""echo "$*" >> "{tmp_path}/calls"
case "$1" in
  create) cat > "{tmp_path}/pod.yaml" ;;
  wait) exit "${{WAIT_EXIT:-0}}" ;;
  get) echo "lookup ghcr.io on 192.0.2.53:53 and [2001:db8::1]:53: no such host" ;;
esac""",
    )
    manifests = [
        workload("one", "a@sha256:1", "b@sha256:2", nodeSelector=NODE),
        workload("two", "b@sha256:2", "c@sha256:3", nodeSelector=NODE),
        workload("elsewhere", "d@sha256:4", "d@sha256:4"),
    ]
    (tmp_path / "app.yaml").write_text(yaml.safe_dump_all(manifests))
    return tmp_path


def pull(folder: Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [SCRIPTS / "pull-images.sh", "pi-roam", folder / "app.yaml", *NODE.values()],
        env={"PATH": f"{folder}:/usr/bin:/bin", **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_it_downloads_each_image_of_the_node_once(pulls: Path) -> None:
    result = pull(pulls)

    assert result.returncode == 0, result.stderr
    pod = yaml.safe_load((pulls / "pod.yaml").read_text())["spec"]
    images = [c["image"] for c in pod["containers"]]
    assert images == ["a@sha256:1", "b@sha256:2", "c@sha256:3"]
    assert pod["nodeSelector"] == NODE
    for item in pod["containers"]:
        assert item["command"] == ["true"]
        assert item["securityContext"]["capabilities"] == {"drop": ["ALL"]}


def test_it_fails_and_cleans_up_when_a_download_fails(pulls: Path) -> None:
    result = pull(pulls, WAIT_EXIT="1")

    assert result.returncode == 1
    assert "Nothing was changed" in result.stderr
    # The log is public
    assert "lookup ghcr.io on <address>:53 and [<address>]:53" in result.stderr
    assert (pulls / "calls").read_text().splitlines()[-1].startswith("delete ")


def test_it_stops_when_it_finds_no_images(pulls: Path) -> None:
    (pulls / "app.yaml").write_text("kind: Namespace\n")

    assert pull(pulls).returncode == 1
    assert not (pulls / "calls").exists()
