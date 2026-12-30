"""Collects what went wrong in recent work, for the improve-skills skill.

    python3 collect.py <output file> [--days 7]

Reads this computer's Claude Code chats about this repo, and the review comments
on its pull requests. Hides secrets, but can't catch every one: keep the output
out of the repo and don't quote it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CHATS = Path.home() / ".claude" / "projects"
MAX_TEXT = 700
MAX_BEFORE = 300  # The end of an answer or error says the most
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
NAMED_SECRET = re.compile(
    rf"""(\b{SECRET_NAME}["']?\s*[=:]\s*)("[^"]*"|'[^']*'|[^\s,}}]+)""", re.IGNORECASE
)
SPOKEN_SECRET = re.compile(
    r"""(\b(?:password|passcode|pin) (?:is |was )?)("[^"\n]+"|'[^'\n]+'|`[^`\n]+`|\S*\d\S*)"""
    r"""|(\b(?:password|passcode|pin) (?:is|was) )\S+""",
    re.IGNORECASE,
)
HIDDEN = "[hidden]"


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
    if (entry.get("origin") or {}).get("kind") != "human" or entry.get("isMeta"):
        return ""
    text = text_of((entry.get("message") or {}).get("content"))
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.DOTALL).strip()
    return "" if text.startswith(("<bash-", "<create-pr-command>")) else text


def is_recent(entry: dict, since: datetime) -> bool:
    stamp = entry.get("timestamp")
    return bool(stamp) and datetime.fromisoformat(stamp.replace("Z", "+00:00")) >= since


def read_entries(path: Path):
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
    messages, failures, skills, commands, before = [], [], [], {}, ""
    for entry in read_entries(path):
        if entry.get("type") == "assistant":
            before = text_of(entry["message"].get("content")).strip() or before
            for call in blocks_of(entry, "tool_use"):
                given = call.get("input") or {}
                commands[call.get("id")] = given.get("command") or call.get("name", "")
                if call.get("name") == "Skill" and given.get("skill") not in skills:
                    skills.append(given.get("skill"))
        if entry.get("type") != "user" or not is_recent(entry, since):
            continue
        if entry.get("uuid") in seen:
            continue
        seen.add(entry.get("uuid"))
        date = entry["timestamp"][:10]
        for result in blocks_of(entry, "tool_result"):
            if result.get("is_error"):
                command = commands.get(result.get("tool_use_id"), "")
                error = text_of(result.get("content"))
                failures.append(
                    {"date": date, "command": clean(command, MAX_BEFORE), "error": ending(error)}
                )
        said = owner_text(entry)
        if said:
            messages.append({"date": date, "before": ending(before), "owner": clean(said)})
    return {
        "chat": path.stem,
        "skills": skills,
        "messages": messages,
        "failures": failures,
    }


def chat_folders(home: Path, repo: Path) -> list[Path]:
    name = re.sub(r"[^A-Za-z0-9]", "-", str(repo))
    folders = home.glob(f"{name}*") if home.is_dir() else []
    return sorted(
        f for f in folders if f.name == name or f.name.startswith(f"{name}--claude-worktrees-")
    )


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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()

    since = datetime.now(timezone.utc) - timedelta(days=args.days)
    repo = Path(run("git", "worktree", "list", "--porcelain").splitlines()[0].split(" ", 1)[1])
    checkout = Path(run("git", "rev-parse", "--show-toplevel").strip())
    if {repo, checkout} & set(args.output.resolve().parents):
        print("Choose an output file outside the repo, because it is public", file=sys.stderr)
        return 2

    paths = [p for folder in chat_folders(CHATS, repo) for p in folder.glob("*.jsonl")]
    paths = [p for p in paths if p.stat().st_mtime >= since.timestamp()]
    paths = sorted(paths, key=lambda p: p.stat().st_mtime)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
