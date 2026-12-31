"""Collects what went wrong in recent work, for the improve-skills skill.

    python3 collect.py <output file> [--days 7]

Reads this computer's Claude Code and Pi Roam chats about this repo, and the review
comments on its pull requests. Hides secrets, but can't catch every one: keep the output
out of the repo and don't quote it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import roam_chats

CHATS = Path.home() / ".claude" / "projects"
MAX_TEXT = 700
MAX_BEFORE = 300  # The end of an answer or error says the most
MAX_PART = 20_000  # Bytes. Agents' tools cut longer output, some without an error
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}

SECRET_NAME = r"[\w-]*(?:password|passwd|secret|token|api[_-]?key|private[_-]?key)[\w-]*"
PRIVATE = [
    re.compile(pattern, re.IGNORECASE | re.DOTALL)
    for pattern in (
        r"-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*-----|\Z)",
        r"K10[0-9a-f]{20,}::\S+",
        r"\b(?:sk|pk|rk)-[\w-]{16,}",
        r"\b(?:gh[a-z]|github_pat|xox[a-z]|glpat|npm)[_-][\w-]{10,}",
        r"\b(?:AKIA|ASIA)[A-Z0-9]{12,}",
        r"\beyJ[\w-]+\.[\w-]+\.[\w-]*",
        r"(?<=bearer )\S+",
        r"(?<=://)[^\s/:@]+:[^\s/@]+(?=@)",
        r"(?<=/sign-in/)\S+",
        r"[\w.+-]+@[\w-]+\.[\w.-]+",
        r"\b10(?:\.\d{1,3}){3}\b",
        r"\b(?:192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2}\b",
        r"(?=[\w+=-]*\d)(?=[\w+=-]*[a-z])[\w+=-]{32,}",
        # An AWS secret key can contain a slash, so it looks like a file path
        r"(?-i:(?<![\w/+])(?=\S*\d)(?=\S*[a-z])(?=\S*[A-Z])[A-Za-z0-9/+]{40}(?![\w/+]))",
    )
]
# A quote without an end was cut, so the secret goes on to the end of the text
NAMED_SECRET = re.compile(
    rf"""(\b{SECRET_NAME}["']?\s*[=:]\s*)("[^"]*(?:"|\Z)|'[^']*(?:'|\Z)|[^\s,}}]+)""", re.IGNORECASE
)
SPOKEN_SECRET = re.compile(
    r"""(\b(?:password|passcode|pin) (?:is |was )?)("[^"\n]+"|'[^'\n]+'|`[^`\n]+`|\S*\d\S*)"""
    r"""|(\b(?:password|passcode|pin) (?:is|was) )\S+""",
    re.IGNORECASE,
)
HIDDEN = "[hidden]"

# Added to a message by the app, in front of what the owner typed
ADDED = re.compile(r"<(system-reminder|ide_\w+)>.*?</\1>", re.DOTALL)
# How a scheduled review opens. See projects/openhands/src/harness/weekly_review.py
REVIEW = "This is the scheduled weekly skills review."
NOT_TYPED = (
    "<bash-",
    "<command-",
    "<local-command-",
    "<create-pr-command>",
    "<task-notification>",
    "<ci-monitor-event>",
    "<agent-message",
)


def redact(text: str) -> str:
    for pattern in PRIVATE:
        text = pattern.sub(HIDDEN, text)
    text = NAMED_SECRET.sub(rf"\1{HIDDEN}", text)
    return SPOKEN_SECRET.sub(lambda m: (m[1] or m[3]) + HIDDEN, text)


def clean(text: str, limit: int = MAX_TEXT) -> str:
    # Hide first. Cutting first could leave half a secret that no pattern matches
    text = redact(text).strip()
    return text if len(text) <= limit else text[:limit] + "..."


def ending(text: str) -> str:
    return redact(text).strip()[-MAX_BEFORE:]


def text_of(content: object) -> str:
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else []
    return "\n".join(b.get("text", "") for b in blocks if isinstance(b, dict))


def blocks_of(entry: dict, kind: str) -> list[dict]:
    content = (entry.get("message") or {}).get("content")
    blocks = content if isinstance(content, list) else []
    return [b for b in blocks if isinstance(b, dict) and b.get("type") == kind]


def owner_text(entry: dict) -> str:
    """What the owner typed, or nothing for events, skills and shell input"""
    # A message typed while the agent is working is saved as an attachment
    queued = entry.get("attachment") or {}
    is_queued = queued.get("type") == "queued_command"
    source = queued if is_queued else entry
    if source.get("isMeta") or source.get("isCompactSummary"):
        return ""
    kind = (source.get("origin") or {}).get("kind")
    if kind not in (None, "human"):
        return ""
    content = queued.get("prompt") if is_queued else (entry.get("message") or {}).get("content")
    text = ADDED.sub("", text_of(content)).strip()
    # Older chats don't say who typed a message, but events in them start with a tag
    return "" if text.startswith(NOT_TYPED if kind else "<") else text


def is_recent(entry: dict, since: datetime) -> bool:
    stamp = entry.get("timestamp")
    return bool(stamp) and datetime.fromisoformat(stamp.replace("Z", "+00:00")) >= since


def read_entries(path: Path):
    if path.name == roam_chats.STORE:
        yield from roam_chats.read_entries(path)
        return
    with path.open(errors="replace") as lines:
        for line in lines:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue  # The last line of a running chat can be incomplete
            if isinstance(entry, dict):
                yield entry


def read_chat(path: Path, since: datetime, seen: set[str]) -> dict:
    """Adds to seen, because a copied chat repeats the messages of the first one"""
    messages, failures, skills, commands, answer = [], [], [], {}, []
    for entry in read_entries(path):
        if entry.get("type") == "assistant":
            # One answer is saved as several entries
            answer.append(text_of(entry["message"].get("content")).strip())
            for call in blocks_of(entry, "tool_use"):
                given = call.get("input") or {}
                commands[call.get("id")] = given.get("command") or call.get("name", "")
                if call.get("name") == "Skill" and given.get("skill") not in skills:
                    skills.append(given.get("skill"))
        if entry.get("type") not in ("user", "attachment"):
            continue
        said, context = owner_text(entry), answer
        if said:
            answer = []
        if not is_recent(entry, since) or entry.get("uuid") in seen:
            continue
        if entry.get("uuid"):
            seen.add(entry["uuid"])
        date = entry["timestamp"][:10]
        for result in blocks_of(entry, "tool_result"):
            if result.get("is_error"):
                command = commands.get(result.get("tool_use_id"), "")
                error = text_of(result.get("content"))
                failures.append(
                    {"date": date, "command": clean(command, MAX_BEFORE), "error": ending(error)}
                )
        if said:
            before = ending("\n".join(part for part in context if part))
            messages.append({"date": date, "before": before, "owner": clean(said)})
    return {
        "chat": path.parent.name if path.name == roam_chats.STORE else path.stem,
        "skills": skills,
        "messages": messages,
        "failures": failures,
    }


def is_inside(path: Path, roots: list[Path]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def started_in(path: Path) -> Path | None:
    return next((Path(e["cwd"]) for e in read_entries(path) if e.get("cwd")), None)


def scheduled_text(entry: dict) -> str:
    """What a schedule in Pi Roam sent"""
    is_scheduled = (entry.get("origin") or {}).get("kind") == "schedule"
    return text_of(entry["message"]["content"]) if is_scheduled else ""


def is_review(path: Path) -> bool:
    return any(
        REVIEW in owner_text(entry) or REVIEW in scheduled_text(entry)
        for entry in read_entries(path)
    )


def find_chats(
    home: Path, roots: list[Path], since: datetime, repo: str | None = None
) -> list[Path]:
    """Recent chats that started in the repo, a folder inside it, or one of its worktrees

    With repo, also chats from any folder that mention that name.
    """
    recent = [p for p in home.glob("*/*.jsonl") if p.stat().st_mtime >= since.timestamp()]
    ours = [
        p
        for p in recent
        if ((folder := started_in(p)) and is_inside(folder, roots))
        or (repo and repo in p.read_text(errors="replace"))
    ]
    ours = [p for p in ours if not is_review(p)]
    return sorted(ours, key=lambda p: p.stat().st_mtime)


def find_roam_chats(home: Path, repo: str, since: datetime) -> list[Path]:
    """Pi Roam's recent chats that mention the repo"""
    return [
        path
        for path in roam_chats.stores(home, since)
        if any(repo in json.dumps(entry) for entry in read_entries(path)) and not is_review(path)
    ]


def without_markup(body: str) -> str:
    body = re.sub(r"<!--.*?-->|<details>.*?</details>", "", body, flags=re.DOTALL)
    return clean(re.sub(r"<[^>]+>", "", body))


def is_trusted(comment: dict) -> bool:
    """Anyone can comment on a public repo, so only the owner and installed bots count"""
    is_bot = (comment.get("user") or {}).get("type") == "Bot"
    return is_bot or comment.get("author_association") in TRUSTED


def trusted_comments(comments: list[dict]) -> list[dict]:
    """Each comment with its answers, which say whether it was right"""
    trusted = [c for c in comments if is_trusted(c)]
    return [
        {
            "from": (comment.get("user") or {}).get("login"),
            "date": (comment.get("created_at") or "")[:10],
            "file": comment.get("path"),
            "link": comment.get("html_url"),
            "comment": without_markup(comment.get("body") or ""),
            "answers": [
                without_markup(answer.get("body") or "")
                for answer in trusted
                if answer.get("in_reply_to_id") == comment.get("id")
            ],
        }
        for comment in trusted
        if not comment.get("in_reply_to_id")
    ]


def run(*command: str) -> str:
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout


def review_comments(since: datetime) -> list[dict]:
    stamp = since.strftime("%Y-%m-%dT%H:%M:%SZ")
    path = f"repos/{{owner}}/{{repo}}/pulls/comments?since={stamp}&per_page=100"
    lines = run("gh", "api", "--paginate", path, "--jq", ".[] | tojson").splitlines()
    return trusted_comments([json.loads(line) for line in lines])


def parts(text: str, limit: int) -> list[tuple[int, int]]:
    """The first and last line of each part. Only a line that is too long itself goes over"""
    found: list[tuple[int, int]] = []
    size = 0
    for number, line in enumerate(text.split("\n"), start=1):
        length = len(line.encode()) + 1  # With its line end
        if found and size + length <= limit:
            found = [*found[:-1], (found[-1][0], number)]
            size += length
        else:
            found = [*found, (number, number)]
            size = length
    return found


def reading_commands(path: Path) -> list[str]:
    return [
        f"sed -n '{first},{last}p' {shlex.quote(str(path))}"
        for first, last in parts(path.read_text(), MAX_PART)
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument(
        "--any-folder", action="store_true", help="on a server, where chats start elsewhere"
    )
    args = parser.parse_args()

    since = datetime.now(timezone.utc) - timedelta(days=args.days)
    listed = run("git", "worktree", "list", "--porcelain").splitlines()
    roots = [Path(line.split(" ", 1)[1]) for line in listed if line.startswith("worktree ")]
    if is_inside(args.output.resolve(), roots):
        print("Choose an output file outside the repo, because it is public", file=sys.stderr)
        return 2

    repo = None
    if args.any_folder:
        repo = run("gh", "repo", "view", "--json", "name", "-q", ".name").strip()
    paths = find_chats(CHATS, roots, since, repo)
    if repo:
        paths = [*paths, *find_roam_chats(roam_chats.HOME, repo, since)]
    seen: set[str] = set()
    chats = [read_chat(path, since, seen) for path in paths]
    chats = [chat for chat in chats if chat["messages"] or chat["failures"]]
    comments = review_comments(since)

    args.output.touch(mode=0o600)
    os.chmod(args.output, 0o600)
    args.output.write_text(
        json.dumps({"chats": chats, "review_comments": comments}, indent=1, ensure_ascii=False)
    )
    messages = sum(len(chat["messages"]) for chat in chats)
    failures = sum(len(chat["failures"]) for chat in chats)
    print(
        f"{len(chats)} chats, {messages} messages from the owner, {failures} failed commands"
        f" and {len(comments)} review comments since {since:%d %B}"
    )
    commands = reading_commands(args.output)
    print(f"Read all {len(commands)} parts, one command at a time:", *commands, sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
