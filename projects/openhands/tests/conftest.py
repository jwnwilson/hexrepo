from pathlib import Path

import pytest
from station_world import Service, World


@pytest.fixture
def world() -> World:
    """Two tasks, waiting to start."""
    world = World()
    world.add("p1")
    world.add("p2")
    return world


@pytest.fixture
def service(world: World, tmp_path: Path) -> Service:
    service = Service(world, tmp_path)
    service.switch(is_on=True)
    return service
