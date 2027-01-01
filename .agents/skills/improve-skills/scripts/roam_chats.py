"""Reads Pi Roam's chats as if they were Claude Code's, for collect.py.

Pi Roam keeps each session in a database of its own, in a format that isn't documented.
projects/pi_roam/plugin/test/skills-review.test.ts fails if a new version changes it.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
import time
from collections.abc import Iterator
from contextlib import closing, suppress
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

HOME = Path.home() / ".local" / "share" / "pi" / "pis"
STORE = "store.sqlite"
# One conversation after the other, because helpers work at the same time as the main agent
RECORDS = 'SELECT record FROM "pi.harness.durable:entries" ORDER BY conversation_id, commit_seq, id'
ATTEMPTS = 3
WAIT_SECONDS = 0.2
SKILL_FILE = re.compile(r"skills/([\w-]+)/SKILL\.md")
TYPED = "pi.harness.input"  # Not a click in a page that a plugin made
CUT = "..."  # How Pi Roam ends a command or error in a script that it shortened
FIRST_NAME = re.compile(r'^\{"\w+":\s*"')
# Its messages are the owner's tasks and replies from Notion
NOTION_TASKS = "hexrepo.agent-tasks"
# The second one is gone, but older chats still name it
AUTOMATIONS = ("superdao.automations", "badlogic.automation")


def connect(path: Path) -> sqlite3.Connection:
    # A stopped session has no second file, and SQLite would have to create one to open it as usual
    is_running = path.with_name(f"{path.name}-wal").exists()
    mode = "mode=ro" if is_running else "immutable=1"
    return sqlite3.connect(f"{path.resolve().as_uri()}?{mode}", uri=True)


def read_records(path: Path) -> list[str]:
    """Tries again, because a session can start or stop while its database is opened"""
    for attempt in range(ATTEMPTS):
        try:
            with closing(connect(path)) as store:
                return [text for (text,) in store.execute(RECORDS)]
        except sqlite3.OperationalError:
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(WAIT_SECONDS)
    return []


def is_readable(path: Path) -> bool:
    try:
        read_entries(path)
    except Exception as error:  # Whatever is wrong with one chat, the others still count
        problem = f"{type(error).__name__}: {error}"
        print(f"Left out the Pi Roam chat {path.parent.name}: {problem}", file=sys.stderr)
        return False
    return True


def changed_at(path: Path) -> float:
    # A running session writes to a second file first, which goes when the session stops.
    # Its changes move to the main file then, so that one is last
    times = [0.0]
    for file in sorted(path.parent.glob(f"{STORE}*"), reverse=True):
        with suppress(FileNotFoundError):
            times = [*times, file.stat().st_mtime]
    return max(times)


def stores(home: Path, since: datetime) -> list[Path]:
    found = sorted(home.glob(f"*/workers/*/{STORE}"))
    recent = [path for path in found if changed_at(path) >= since.timestamp()]
    return [path for path in recent if is_readable(path)]


def origin_of(record: dict) -> str:
    author = (record.get("data") or {}).get("author") or {}
    if author.get("plugin") in AUTOMATIONS:
        return "schedule"
    is_owner = author.get("kind") == "person" or author.get("plugin") == NOTION_TASKS
    return "human" if is_owner and record.get("kind") == TYPED else "other"


def typed_text(record: dict, texts: list[str]) -> str:
    """Without the sender and what others said, which come first, and files, which come last"""
    if record.get("kind") != TYPED:
        return "\n".join(texts)
    place = 2 if record["data"].get("chat") else 1
    return texts[place]


def arguments(value: object, name: str = "") -> str:
    """As plain text, because the patterns that hide secrets miss some in JSON"""
    if isinstance(value, dict):
        return "\n".join(arguments(part, key) for key, part in value.items())
    if isinstance(value, list):
        return "\n".join(arguments(part, name) for part in value)
    text = str(value)
    return text if name in ("", "command") else f'{name}="{text.replace(chr(34), chr(39))}"'


def without_cut_line(text: str) -> str:
    """Half a secret looks like no secret, so the line that was cut can't stay"""
    return text.rpartition("\n")[0] if text.endswith(CUT) else text


def script_arguments(text: str) -> str:
    try:
        return arguments(json.loads(text))
    except ValueError:  # It was cut
        plain = re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), text)
        return without_cut_line(FIRST_NAME.sub("", plain))


def tool_use(call_id: str, name: str, given: dict) -> dict:
    return {"type": "tool_use", "id": call_id, "name": name, "input": given}


def tool_result(call_id: str, content: str, is_error: bool) -> dict:
    return {
        "type": "tool_result",
        "tool_use_id": call_id,
        "is_error": is_error,
        "content": content,
    }


def blocks_of(message: dict) -> list[dict]:
    content = message.get("content") or []
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def texts_of(message: dict) -> list[str]:
    return [block["text"] for block in blocks_of(message) if block["type"] == "text"]


def answer_blocks(message: dict) -> list[dict]:
    content = blocks_of(message)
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
        command = f"{call['name']} {script_arguments(call.get('args') or '{}')}"
        error = without_cut_line(call.get("error") or "")
        yield (
            tool_use(call_id, call["name"], {"command": command}),
            tool_result(call_id, error, call.get("status") == "error"),
        )


def as_claude_code(record: dict, message: dict) -> Iterator[dict]:
    stamp = message.get("timestamp")
    moment = stamp and datetime.fromtimestamp(stamp / 1000, timezone.utc).isoformat()
    texts = texts_of(message)
    if message["role"] == "assistant":
        yield {"type": "assistant", "message": {"content": answer_blocks(message)}}
    elif message["role"] == "toolResult":
        pairs = list(script_calls(message))
        yield {"type": "assistant", "message": {"content": [used for used, _ in pairs]}}
        is_error = bool(message.get("isError"))
        result = tool_result(message["toolCallId"], "\n".join(texts), is_error)
        results = [result, *(ended for _, ended in pairs)]
        yield {"type": "user", "timestamp": moment, "message": {"content": results}}
    elif message["role"] == "user":
        yield {
            "type": "user",
            "timestamp": moment,
            "origin": {"kind": origin_of(record)},
            "message": {"content": typed_text(record, texts)},
        }


@lru_cache(maxsize=None)
def read_entries(path: Path) -> tuple[dict, ...]:
    """Reads each chat once, so that it can't disappear halfway"""
    records = [json.loads(text) for text in read_records(path)]
    return tuple(
        entry
        for record in records
        for message in record.get("model") or []
        for entry in as_claude_code(record, message)
    )
