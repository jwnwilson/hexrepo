"""Notion's rich text, as the markdown the task board shows."""

from typing import Any

import pytest

from harness_helper.adaptor.notion_markdown import to_markdown


def part(content: str, link: str | None = None, **marks: bool) -> dict[str, Any]:
    return {"plain_text": content, "href": link, "annotations": {**marks}}


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        ([part("- one\n- **two**")], "- one\n- **two**"),
        ([part("Use "), part("B ", bold=True), part("now")], "Use **B** now"),
        ([part("a", bold=True), part("b", bold=True)], "**ab**"),
        ([part("both", bold=True, italic=True)], "***both***"),
        ([part("one\ntwo", bold=True)], "**one**\n**two**"),
        ([part("old", strikethrough=True)], "~~old~~"),
        ([part("a*b", code=True)], "`a*b`"),
        ([part("a`b", code=True)], "`` a`b ``"),
        ([part("a = 1\nb = 2", code=True)], "\n```\na = 1\nb = 2\n```\n"),
        ([part("PR [1]", "https://x.y/1")], r"[PR \[1\]](<https://x.y/1>)"),
        ([part("https://x.y", "https://x.y")], "https://x.y"),
        ([part("click", "javascript:alert(1)")], "click"),
        ([part("x", "https://x.y/>evil")], "[x](<https://x.y/%3Eevil>)"),
        ([part(" ", bold=True)], " "),
        ([{"plain_text": "bare", "href": None}], "bare"),
    ],
)
def test_keeps_the_formatting(parts: list[Any], expected: str) -> None:
    assert to_markdown(parts) == expected
