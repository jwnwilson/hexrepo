"""Asks the approval service, which has the key that no agent may get."""

from typing import Any

import httpx

from harness_helper.adaptor.http import call
from harness_helper.domain.approval_desk import NotApproved
from harness_helper.domain.errors import ServiceError
from harness_helper.domain.models import Offer

SERVICE = "The approval service"
APPROVE_SECONDS = 12
# Pi Roam gives each request of the board 30 seconds in all, and one can ask both
LOOK_SECONDS = 6


class RemoteDesk:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def look(self, page_id: str) -> Offer:
        answer = self._ask("look", {"id": page_id}, LOOK_SECONDS)
        try:
            offer = answer["offer"]
            return Offer(bool(offer["is_open"]), str(offer["hint"]), offer["commit"])
        except (KeyError, TypeError):
            raise ServiceError(f"{SERVICE} sent an unexpected response") from None

    def approve(self, page_id: str, commit: str, email: str | None) -> None:
        asked = {"id": page_id, "commit": commit, "email": email}
        answer = self._ask("approve", asked, APPROVE_SECONDS)
        if isinstance(answer, dict) and "refused" in answer:
            raise NotApproved(str(answer["refused"]))

    def _ask(self, what: str, body: dict[str, str | None], seconds: int) -> Any:
        path = f"/approvals/{what}"
        return call(self._client, SERVICE, "POST", path, json=body, timeout=seconds)


def desk_at(url: str) -> RemoteDesk:
    return RemoteDesk(httpx.Client(base_url=url))
