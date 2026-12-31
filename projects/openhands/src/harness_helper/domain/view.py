"""Reads the Notion view in a link."""

from urllib.parse import parse_qs, urlsplit
from uuid import UUID


def view_id_in(link: str) -> str | None:
    """The view in the address of a Notion page, such as `...?v=1a2b...`."""
    try:
        parts = urlsplit(link)
        view = parse_qs(parts.query).get("v", [""])[0]
        return str(UUID(view)) if parts.scheme == "https" else None
    except ValueError:
        return None
