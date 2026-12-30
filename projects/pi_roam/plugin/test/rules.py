"""The shared task rules with stand-ins for Notion and GitHub, and the plugin for
its sessions. Ends well once a task went from To Do to Done.

Usage: rules.py <projects/openhands> <folder for the sessions>
"""

import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

openhands, folder = Path(sys.argv[1]), sys.argv[2]
sys.path[:0] = [str(openhands / "src"), str(openhands / "tests")]

from station_world import PULL, Service, World

from notion_station.agents import Tool
from notion_station.notion import Status
from notion_station.pi_roam import PiRoamAgent

PASSES = 100


def run_until(service: Service, status: Status) -> None:
    for _ in range(PASSES):
        service.run(timedelta(seconds=30))
        if service.world.status_of("p1") == status:
            return
        time.sleep(0.1)
    sys.exit(f"Never reached {status}: {service.world.our_comments}")


with TemporaryDirectory() as state:
    now = datetime.now(UTC)
    world = World()
    world.add("p1", edited_at=now - timedelta(hours=1))
    agent = PiRoamAgent(sys.stdin, sys.stdout)
    tool = Tool("Pi Roam", "https://roam.example.com/x/p/session", folder)
    service = Service(world, Path(state), now, tool, agent)
    service.switch(is_on=True)

    run_until(service, Status.BLOCKED)
    assert "Which footer?" in world.our_comments[-1]

    world.owner_says("The blue one")
    world.pull = PULL
    run_until(service, Status.IN_REVIEW)
    assert "Done, blue." in world.our_comments[-1]

    world.approved = True
    run_until(service, Status.DONE)
    assert world.merged == [PULL.head]
