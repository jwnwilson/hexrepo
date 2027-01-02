"""Render a snapshot: git diff --no-color | python3 build.py > review.html."""

import ast
import hashlib
import json
import re
import sys
from pathlib import Path


def git_path(value):
    """Git C-quotes paths containing controls or (by default) non-ASCII bytes."""
    if value.startswith('"'):
        try:
            return ast.literal_eval("b" + value).decode("utf-8", "replace")
        except (SyntaxError, ValueError):
            pass
    return value


def parse(patch):
    files = []
    file = None
    hunk = False
    for line in patch.split("\n"):
        if line.startswith("diff --git "):
            path = line[11:].split(" b/", 1)[-1]
            file = {
                "path": path,
                "rows": [],
                "added": 0,
                "removed": 0,
                "status": "Modified",
            }
            files.append(file)
            hunk = False
        elif file is None:
            continue
        elif match := re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line):
            a, b = map(int, match.groups())
            file["rows"].append(["@", None, None, line])
            hunk = True
        elif hunk and line[:1] in ("+", "-", " "):
            tag = line[0]
            file["rows"].append(
                [tag, None if tag == "+" else a, None if tag == "-" else b, line[1:]]
            )
            a += tag != "+"
            b += tag != "-"
            file["added"] += tag == "+"
            file["removed"] += tag == "-"
        elif hunk and line.startswith(r"\ No newline at end of file"):
            file["rows"].append(["@", None, None, line])
        elif not hunk:
            if line.startswith(("--- ", "+++ ")):
                path = git_path(line[4:].rstrip("\t"))
                if path.startswith(("a/", "b/")):
                    file["path"] = path[2:]
            elif line.startswith("rename to "):
                file.update(path=git_path(line[10:]), status="Renamed")
            elif line.startswith("new file mode"):
                file["status"] = "Added"
            elif line.startswith("deleted file mode"):
                file["status"] = "Deleted"
            elif line.startswith(("old mode ", "new mode ")):
                file["rows"].append(["@", None, None, line])
            elif line.startswith("Binary files "):
                file["rows"].append(["@", None, None, "Binary contents differ"])
    return files


def render(patch):
    data = {"id": hashlib.sha256(patch.encode()).hexdigest(), "files": parse(patch)}
    template = Path(__file__).with_name("widget.html").read_text()
    # Keep even a very long source line readable through Roam's paged file tool.
    payload = json.dumps(data, ensure_ascii=True)
    chunks = [
        json.dumps(payload[i : i + 2048]).replace("<", r"\u003c")
        for i in range(0, len(payload), 2048)
    ]
    expression = "JSON.parse([\n" + ",\n".join(chunks) + '\n].join(""))'
    return template.replace("/*SNAPSHOT*/null", expression)


if __name__ == "__main__":
    print(render(sys.stdin.buffer.read().decode("utf-8", "replace")))
