from pathlib import Path

import pytest
from rendered import Manifest, render
from stand_ins import connect, copy_projects


@pytest.fixture(scope="session")
def manifests() -> list[Manifest]:
    """What a deploy applies, with the number of sandboxes in the repo."""
    return render()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return copy_projects(tmp_path)


@pytest.fixture
def cluster(project: Path) -> Path:
    """The same, with settings and a stand-in for the cluster."""
    return connect(project)
