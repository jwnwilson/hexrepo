"""Asks the approval service, which has the key that no agent may get."""

from collections.abc import Mapping
from typing import Any

import httpx

from harness_helper.adaptor.http import call
from harness_helper.domain.approval_desk import NotApproved
from harness_helper.domain.errors import ServiceError
from harness_helper.domain.models import Offer, PullOffer

SERVICE = "The approval service"
UNEXPECTED = f"{SERVICE} sent an unexpected response"
APPROVE_SECONDS = 12
# Pi Roam gives each request of the board 30 seconds in all, and one can ask both
LOOK_SECONDS = 6
LIST_SECONDS = 20  # It asks GitHub about each one


def _offer(offer: Any) -> Offer:
    return Offer(bool(offer["is_open"]), str(offer["hint"]), offer["commit"])


def _pull(pull: Any) -> PullOffer:
    offer = _offer(pull["offer"])
    return PullOffer(int(pull["number"]), str(pull["title"]), str(pull["url"]), offer)


class RemoteDesk:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def look(self, page_id: str) -> Offer:
        answer = self._ask("look", {"id": page_id}, LOOK_SECONDS)
        try:
            return _offer(answer["offer"])
        except (KeyError, TypeError):
            raise ServiceError(UNEXPECTED) from None

    def approve(self, page_id: str, commit: str, email: str | None) -> None:
        asked = {"id": page_id, "commit": commit, "email": email}
        self._ask("approve", asked, APPROVE_SECONDS)

    def pulls(self) -> tuple[PullOffer, ...]:
        return self._pulls("pulls", {}, LIST_SECONDS)

    def look_at(self, number: int) -> PullOffer:
        (pull,) = self._pulls("pulls/look", {"number": number}, LOOK_SECONDS)
        return pull

    def approve_pull(self, number: int, commit: str, email: str | None) -> PullOffer:
        asked = {"number": number, "commit": commit, "email": email}
        (pull,) = self._pulls("pulls/approve", asked, APPROVE_SECONDS)
        return pull

    def _pulls(
        self, what: str, body: Mapping[str, object], seconds: int
    ) -> tuple[PullOffer, ...]:
        answer = self._ask(what, body, seconds)
        try:
            return tuple(_pull(pull) for pull in answer["pulls"])
        except (KeyError, TypeError, ValueError):
            raise ServiceError(UNEXPECTED) from None

    def _ask(self, what: str, body: Mapping[str, object], seconds: int) -> Any:
        path = f"/approvals/{what}"
        answer = call(self._client, SERVICE, "POST", path, json=body, timeout=seconds)
        if isinstance(answer, dict) and "refused" in answer:
            raise NotApproved(str(answer["refused"]))
        return answer


def desk_at(url: str) -> RemoteDesk:
    return RemoteDesk(httpx.Client(base_url=url))
