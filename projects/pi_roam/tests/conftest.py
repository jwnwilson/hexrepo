import pytest
from rendered import Manifest, render


@pytest.fixture(scope="session")
def manifests() -> list[Manifest]:
    """What a deploy applies, with the number of sandboxes in the repo."""
    return render()
