"""Validate this PR's review evidence and wait for its selected CI workflows."""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path, PurePosixPath

import yaml

HEADINGS = (
    "What changed",
    "Try it",
    "See it",
    "How to review",
    "Checks",
    "Not checked",
    "After merging",
)
SELF = ".github/workflows/review-evidence.yaml"
UI = (
    "**/*.html",
    "**/*.htm",
    "**/*.css",
    "**/*.scss",
    "**/*.tsx",
    "**/*.jsx",
    "**/*.vue",
    "**/*.svelte",
    "projects/aipet/apps/client/**",
    "projects/aipet_fe/src/**",
    "projects/llm_training_service/ui/src/**",
    "projects/openhands/apps/**",
    "projects/pi_roam/widgets/**",
    "projects/pi_roam/plugin/*-page.ts",
)


def matches(path, patterns):
    selected = False
    for pat in patterns:
        if path.full_match(pat.removeprefix("!")):
            selected = not pat.startswith("!")
    return selected


def check_body(body, paths):
    visible = re.sub(r"<!--.*?(?:-->|\Z)", "", body or "", flags=re.DOTALL)
    # Ignore fenced examples: quoting the template isn't filling it in.
    sections = {}
    key = fence = None
    for line in visible.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence:
            if line.strip().startswith(fence) and set(line.strip()) == {fence[0]}:
                fence = None
        elif marker:
            fence = marker[1]
            if key:
                sections[key].append("code example")
        elif line.startswith("## "):
            key = line[3:].strip()
            if key in sections:
                return ["Duplicate section heading"]
            sections[key] = []
        elif key:
            sections[key].append(line)
    errors = [
        f"Missing or empty: ## {h}"
        for h in HEADINGS
        if not any(s.strip() for s in sections.get(h, []))
    ]
    see = "\n".join(sections.get("See it", []))
    if any(matches(PurePosixPath(p), UI) for p in paths):
        image = re.search(
            r'!\[[^\]\n]*\]\(https://[^\s)]+\)|<img\b[^>]*\bsrc=["\']https://[^"\']+',
            see,
            re.IGNORECASE,
        )
        exception = re.search(r"^Media exception:[ \t]+\S", see, re.MULTILINE)
        refs = {
            label.casefold()
            for label in re.findall(
                r"^\[([^\]\n]+)\]:\s+https://\S+", visible, re.MULTILINE
            )
        }
        referenced = any(
            (label or alt).casefold() in refs
            for alt, label in re.findall(r"!\[([^\]\n]*)\]\[([^\]\n]*)\]", see)
        )
        if not image and not referenced and not exception:
            errors.append(
                "UI files changed: in See it, embed review media or write “Media exception: <specific reason>”."
            )
    return errors


def workflows(paths):
    expected = []
    for f in sorted(Path(".github/workflows").glob("*.y*ml")):
        if str(f) == SELF:
            continue
        # BaseLoader preserves the YAML key `on` and resolves path-list aliases.
        config = yaml.load(f.read_text(), Loader=yaml.BaseLoader)
        events = config["on"]
        if "pull_request" not in events:
            continue
        trigger = events["pull_request"] or {}
        if set(trigger) - {"branches", "paths"}:
            raise ValueError(
                f"Unrecognised PR filter in {f}; teach the gate to match it"
            )
        if "branches" in trigger and not matches(
            PurePosixPath("main"), trigger["branches"]
        ):
            continue
        if "paths" not in trigger or any(
            matches(PurePosixPath(p), trigger["paths"]) for p in paths
        ):
            expected.append(str(f))
    return expected


def run_status(runs, path, sha, branch, repo, pr):
    candidates = [
        r
        for r in runs
        if r["path"] == path
        and r["head_sha"] == sha
        and r["head_branch"] == branch
        and (r["head_repository"] or {}).get("full_name") == repo
        and (
            not r["pull_requests"] or any(p["number"] == pr for p in r["pull_requests"])
        )
    ]
    if not candidates:
        return "missing"
    r = max(candidates, key=lambda r: (r["id"], r.get("run_attempt", 1)))
    return r["conclusion"] if r["status"] == "completed" else r["status"]


def main():
    pr = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["pull_request"]
    head = pr["head"]
    files = (
        subprocess.check_output(
            [
                "git",
                "diff",
                "--no-renames",
                "--name-only",
                "-z",
                pr["base"]["sha"] + "..." + head["sha"],
            ]
        )
        .decode(errors="replace")
        .split("\0")[:-1]
    )
    errors = check_body(pr["body"], files)
    if errors:
        sys.exit("\n".join(errors))
    expected = workflows(files)
    if not expected:
        sys.exit("No applicable CI workflows found; expected at least the secret scan.")
    print("Waiting for:", ", ".join(expected), flush=True)
    endpoint = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/runs?event=pull_request&head_sha={head['sha']}&per_page=100"
    start = time.monotonic()
    while True:
        pages = json.loads(
            subprocess.check_output(["gh", "api", "--paginate", "--slurp", endpoint])
        )
        runs = [run for page in pages for run in page["workflow_runs"]]
        statuses = {
            path: run_status(
                runs,
                path,
                head["sha"],
                head["ref"],
                head["repo"]["full_name"],
                pr["number"],
            )
            for path in expected
        }
        print(statuses, flush=True)
        if "missing" in statuses.values() and time.monotonic() - start >= 180:
            sys.exit(
                "Expected workflow missing after 3 minutes. After retargeting, reopen the PR to trigger CI; for >300 changed files, split the PR so GitHub evaluates every path. If Actions was delayed, rerun the gate once the workflows appear."
            )
        if all(s == "success" for s in statuses.values()):
            return
        if any(
            s
            in (
                "failure",
                "cancelled",
                "skipped",
                "neutral",
                "timed_out",
                "action_required",
                "stale",
                "startup_failure",
            )
            for s in statuses.values()
        ):
            sys.exit("Fix or rerun the failed workflow, then rerun this gate.")
        time.sleep(30)


if __name__ == "__main__":
    main()
