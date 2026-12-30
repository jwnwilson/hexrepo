"""Notion's rich text as markdown, for a page that draws markdown."""

import re
from collections.abc import Iterator
from itertools import groupby
from typing import Any

# In this order, the last one ends up on the outside
MARKS = (("strikethrough", "~~"), ("italic", "*"), ("bold", "**"))


def safe_link(link: str | None) -> str | None:
    return link if link and link.startswith("https://") else None


def plain(rich_text: Any) -> str:
    return "".join(part["plain_text"] for part in rich_text).strip()


def to_markdown(rich_text: Any) -> str:
    """Markdown typed into a comment stays as it is, so that it works too."""
    return "".join(_parts(rich_text))


def _style(part: Any) -> tuple[frozenset[str], str | None]:
    marks = {name for name, is_on in part.get("annotations", {}).items() if is_on}
    known = {name for name, _ in MARKS} | {"code"}
    return frozenset(marks & known), safe_link(part.get("href"))


def _parts(rich_text: Any) -> Iterator[str]:
    # Together, or two bold parts in a row would give "**a****b**"
    for (marks, link), parts in groupby(rich_text, key=_style):
        text = "".join(part["plain_text"] for part in parts)
        if "code" in marks:
            yield _code(text)
            continue
        # Markdown's marks can't go on past the end of a paragraph
        yield "\n".join(_line(line, marks, link) for line in text.split("\n"))


def _code(text: str) -> str:
    longest = max((len(run) for run in re.findall("`+", text)), default=0)
    if "\n" in text:
        fence = "`" * max(3, longest + 1)
        return f"\n{fence}\n{text}\n{fence}\n"
    fence = "`" * (longest + 1)
    space = " " if longest else ""
    return f"{fence}{space}{text}{space}{fence}"


def _line(line: str, marks: frozenset[str], link: str | None) -> str:
    text = line.strip()
    if not text:
        return line
    drawn = text
    if link and link != text:
        name = re.sub(r"([\[\]])", r"\\\1", text)
        address = link.replace("<", "%3C").replace(">", "%3E")
        drawn = f"[{name}](<{address}>)"
    for mark, sign in MARKS:
        if mark in marks:
            drawn = f"{sign}{drawn}{sign}"
    # "** a**" isn't bold
    return line.replace(text, drawn, 1)
