"""Reads Pi Roam's chats as if they were Claude Code's, for collect.py.

Pi Roam keeps each session in a database of its own, in a format that isn't documented.
projects/pi_roam/plugin/test/skills-review.test.ts fails if a new version changes it.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home() / ".local" / "share" / "pi" / "pis"
STORE = "store.sqlite"
# One conversation after the other, because helpers work at the same time as the main agent
RECORDS = 'SELECT record FROM "pi.harness.durable:entries" ORDER BY conversation_id, commit_seq, id'
SENDER = "<sender "  # Pi Roam puts who sent a message in front of it
SKILL_FILE = re.compile(r"skills/([\w-]+)/SKILL\.md")
# Its messages are the owner's tasks and replies from Notion
NOTION_TASKS = "hexrepo.agent-tasks"
SCHEDULES = "badlogic.automation"


def connect(path: Path) -> sqlite3.Connection:
    # A stopped session has no second file, and SQLite would have to create one to open it as usual
    is_running = path.with_name(f"{path.name}-wal").exists()
    mode = "mode=ro" if is_running else "immutable=1"
    return sqlite3.connect(f"{path.resolve().as_uri()}?{mode}", uri=True)


def is_readable(path: Path) -> bool:
    try:
        with closing(connect(path)) as store:
            store.execute(RECORDS).fetchone()
    except sqlite3.Error as error:
        print(f"Left out the Pi Roam chat {path.parent.name}: {error}", file=sys.stderr)
        return False
    return True


def stores(home: Path) -> list[Path]:
    return [path for path in sorted(home.glob(f"*/workers/*/{STORE}")) if is_readable(path)]


def origin_of(author: dict) -> str:
    if author.get("kind") == "person" or author.get("plugin") == NOTION_TASKS:
        return "human"
    return "schedule" if author.get("plugin") == SCHEDULES else "other"


def tool_use(call_id: str, name: str, given: dict) -> dict:
    return {"type": "tool_use", "id": call_id, "name": name, "input": given}


def tool_result(call_id: str, content: object, is_error: bool) -> dict:
    return {
        "type": "tool_result",
        "tool_use_id": call_id,
        "is_error": is_error,
        "content": content,
    }


def answer_blocks(content: list[dict]) -> list[dict]:
    blocks = [block for block in content if block.get("type") == "text"]
    calls = [block for block in content if block.get("type") == "toolCall"]
    used = [tool_use(call["id"], call["name"], call.get("arguments") or {}) for call in calls]
    # Agents here open a skill's file, instead of loading it by name
    opened = SKILL_FILE.findall(json.dumps([call["input"] for call in used]))
    return [*blocks, *used, *(tool_use("", "Skill", {"skill": name}) for name in opened)]


def script_calls(message: dict) -> Iterator[tuple[dict, dict]]:
    """What a script ran, with how it ended"""
    for call in (message.get("details") or {}).get("calls") or []:
        call_id = f"{message['toolCallId']}/{call['id']}"
        command = f"{call['name']} {call.get('args', '')}"
        yield (
            tool_use(call_id, call["name"], {"command": command}),
            tool_result(call_id, call.get("error", ""), call.get("status") == "error"),
        )


def as_claude_code(message: dict, author: dict) -> Iterator[dict]:
    moment = datetime.fromtimestamp(message["timestamp"] / 1000, timezone.utc).isoformat()
    content = message.get("content") or []
    if message["role"] == "assistant":
        yield {"type": "assistant", "message": {"content": answer_blocks(content)}}
    elif message["role"] == "toolResult":
        pairs = list(script_calls(message))
        yield {"type": "assistant", "message": {"content": [used for used, _ in pairs]}}
        result = tool_result(message["toolCallId"], content, bool(message.get("isError")))
        results = [result, *(ended for _, ended in pairs)]
        yield {"type": "user", "timestamp": moment, "message": {"content": results}}
    elif message["role"] == "user":
        typed = [block for block in content if not block.get("text", "").startswith(SENDER)]
        origin = {"kind": origin_of(author)}
        yield {
            "type": "user",
            "timestamp": moment,
            "origin": origin,
            "message": {"content": typed},
        }


def read_entries(path: Path) -> Iterator[dict]:
    with closing(connect(path)) as store:
        for (text,) in store.execute(RECORDS):
            record = json.loads(text)
            author = (record.get("data") or {}).get("author") or {}
            for message in record.get("model") or []:
                yield from as_claude_code(message, author)
