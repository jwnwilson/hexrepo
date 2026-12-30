import re
from pathlib import Path

from notion_station.notion import Status

README = Path(__file__).parents[1] / "README.md"


def test_readme_says_who_sets_each_status() -> None:
    rows = dict(
        re.findall(r"^ *\| (.+?) \| (You|Server) \|", README.read_text(), re.MULTILINE)
    )
    # The server only reads Ready. It sets every other status it knows about
    assert {name for name, who in rows.items() if who == "Server"} == (
        set(Status) - {Status.READY}
    )
    assert rows[Status.READY] == "You"
