"""The names of the people who write on tasks.

Nothing depends on them, so a name that can't be read is only missing.
"""

import logging
from collections.abc import Callable, Iterator
from typing import Any

from harness_helper.domain.errors import NotFound, Refused, ServiceError

MAX_NAME = 80
PAGE_SIZE = 100

logger = logging.getLogger(__name__)


def _name(user: Any) -> str | None:
    """On one line. Notion leaves it out without the permission to read it."""
    return " ".join((user.get("name") or "").split())[:MAX_NAME].rstrip() or None


def _email(user: Any) -> str:
    return ((user.get("person") or {}).get("email") or "").casefold()


class People:
    """Remembers who it found, but asks again about the others: the owner may just
    have allowed the connection to read names."""

    def __init__(self, call: Callable[..., Any]) -> None:
        self._call = call
        self._by_id: dict[str, str] = {}
        self._by_email: dict[str, str] = {}

    def is_allowed(self) -> bool:
        """Whether the connection may read names at all."""
        try:
            self._call("GET", "/v1/users", params={"page_size": 1})
        except Refused:
            return False
        return True

    def name(self, user_id: str) -> str | None:
        return self._find(self._by_id, user_id, self._ask_for)

    def name_now(self, user_id: str) -> str | None:
        """None only if Notion says so. Any other problem is an error."""
        try:
            return self._ask_for(user_id)
        except (NotFound, Refused):
            return None

    def email_now(self, user_id: str) -> str | None:
        """The same, for the address."""
        try:
            user = self._call("GET", f"/v1/users/{user_id}")
        except (NotFound, Refused):
            return None
        return _email(user) or None

    def name_of_email(self, email: str) -> str | None:
        """Only if the connection may also read email addresses."""
        address = email.strip().casefold()
        return self._find(self._by_email, address, self._search) if address else None

    def _find(
        self, known: dict[str, str], key: str, look_up: Callable[[str], str | None]
    ) -> str | None:
        if key in known:
            return known[key]
        try:
            name = look_up(key)
        except ServiceError as error:
            logger.warning("Could not read a person's name. %s", error)
            return None
        if name:
            known[key] = name
        return name

    def _ask_for(self, user_id: str) -> str | None:
        return _name(self._call("GET", f"/v1/users/{user_id}"))

    def _search(self, address: str) -> str | None:
        for user in self._everyone():
            if _email(user) == address:
                return _name(user)
        return None

    def _everyone(self) -> Iterator[Any]:
        params: dict[str, Any] = {"page_size": PAGE_SIZE}
        while True:
            found = self._call("GET", "/v1/users", params=params)
            yield from found["results"]
            if not found["has_more"]:
                return
            params = {**params, "start_cursor": found["next_cursor"]}
