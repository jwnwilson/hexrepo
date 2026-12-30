"""Prints what the shared rules answer for a board: its list, then one task.

Usage: answers.py <projects/openhands>
"""

import json
import sys
from pathlib import Path

openhands = Path(sys.argv[1])
sys.path[:0] = [str(openhands / "src"), str(openhands / "tests")]

from fake_notion import NOW, FakeNotion

from notion_station.board import handle

notion = FakeNotion()
priority = {"type": "select", "select": {"name": "High"}}
page_id = notion.add(1, "Blocked", Priority=priority)
notion.say(page_id, "Which footer?")
answers = [
    handle(request, notion.board(), lambda: True, NOW, "Pi Roam", lambda _: None)
    for request in ({"do": "list"}, {"do": "read", "id": page_id})
]
print(json.dumps(answers))
