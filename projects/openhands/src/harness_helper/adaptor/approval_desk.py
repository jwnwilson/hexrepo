"""Asks the approval service, which has the key that no agent may get."""

from typing import Any

import httpx

from harness_helper.adaptor.http import call
from harness_helper.domain.approval_desk import NotApproved
from harness_helper.domain.errors import ServiceError
from harness_helper.domain.models import Offer

SERVICE = "The approval service"
TIMEOUT_SECONDS = 12  # Someone is waiting


class RemoteDesk:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def look(self, page_id: str) -> Offer:
        answer = self._ask("look", {"id": page_id})
        try:
            offer = answer["offer"]
            return Offer(bool(offer["is_open"]), str(offer["hint"]), offer["commit"])
        except (KeyError, TypeError):
            raise ServiceError(f"{SERVICE} sent an unexpected response") from None

    def approve(self, page_id: str, commit: str, email: str | None) -> None:
        asked = {"id": page_id, "commit": commit, "email": email}
        answer = self._ask("approve", asked)
        if isinstance(answer, dict) and "refused" in answer:
            raise NotApproved(str(answer["refused"]))

    def _ask(self, what: str, body: dict[str, str | None]) -> Any:
        return call(self._client, SERVICE, "POST", f"/approvals/{what}", json=body)


def desk_at(url: str) -> RemoteDesk:
    return RemoteDesk(httpx.Client(base_url=url, timeout=TIMEOUT_SECONDS))
