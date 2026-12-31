"""Starts, checks and stops sessions in OpenHands."""

import logging
import re
from datetime import datetime
from typing import Any

import httpx

from harness.agent_profile import PROFILES
from harness_helper.adaptor.http import call
from harness_helper.domain.errors import Busy, Full, NotFound, ServiceError

# Replies that only the OpenHands chat shows. See infra/agent/CLAUDE.md.
HIDDEN = r"<!-- suggestions: (?:(?!-->).)*-->"
SUGGESTIONS = re.compile(rf"^[ \t]*{HIDDEN}[ \t]*(?:\n|\Z)|{HIDDEN}\s*\Z", re.MULTILINE)
CONVERSATIONS = "/api/conversations"
RENAME_TIMEOUT = 5  # Seconds. It must not hold up the work

logger = logging.getLogger(__name__)


def _message(text: str) -> dict[str, Any]:
    return {"role": "user", "content": [{"type": "text", "text": text}]}


class OpenHandsAgent:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def _call(self, method: str, path: str, **options: Any) -> Any:
        return call(self._client, "OpenHands", method, path, **options)

    def profile_id(self) -> str:
        """The agent chosen in OpenHands, so either kind of Claude login works."""
        active = self._call("GET", PROFILES)["active_agent_profile_id"]
        if not active:
            raise ServiceError("OpenHands has no agent chosen: run make claude-login")
        return str(active)

    def status(self, conversation_id: str) -> str | None:
        try:
            session = self._call("GET", f"{CONVERSATIONS}/{conversation_id}")
        except NotFound:
            return None
        return str(session["execution_status"])

    def start(
        self, conversation_id: str, folder: str, prompt: str, title: str, project: str
    ) -> None:
        # It takes no title here. The rules rename it in their next pass
        body = {
            "conversation_id": conversation_id,
            "agent_profile_id": self.profile_id(),
            "workspace": {"kind": "LocalWorkspace", "working_dir": folder},
            "initial_message": _message(prompt),
            "autotitle": False,
        }
        self._call("POST", CONVERSATIONS, json=body)

    def send(self, conversation_id: str, text: str) -> None:
        path = f"{CONVERSATIONS}/{conversation_id}/events"
        try:
            self._call("POST", path, json={**_message(text), "run": True})
        except Full:
            # OpenHands saved the message, so sending it again would repeat it
            self.resume(conversation_id)

    def resume(self, conversation_id: str) -> None:
        """Runs the agent on messages that were saved but not answered."""
        try:
            self._call("POST", f"{CONVERSATIONS}/{conversation_id}/run")
        except Busy:
            logger.info("Session %s is already running", conversation_id)

    def has_message(self, conversation_id: str, text: str, since: datetime) -> bool:
        params = {
            "source": "user",
            "kind": "MessageEvent",
            "timestamp__gte": since.isoformat(),
        }
        path = f"{CONVERSATIONS}/{conversation_id}/events/search"
        found = self._call("GET", path, params=params)["items"]
        contents = (event["llm_message"]["content"] for event in found)
        return any(part.get("text") == text for parts in contents for part in parts)

    def stop(self, conversation_id: str) -> None:
        # "pause" would let the current step finish, which can be the whole task
        self._call("POST", f"{CONVERSATIONS}/{conversation_id}/interrupt")

    def rename(self, conversation_id: str, title: str) -> None:
        # OpenHands may wait until the agent's current step is done
        path = f"{CONVERSATIONS}/{conversation_id}"
        self._call("PATCH", path, json={"title": title}, timeout=RENAME_TIMEOUT)

    def last_message(self, conversation_id: str) -> str:
        path = f"{CONVERSATIONS}/{conversation_id}/agent_final_response"
        match self._call("GET", path):
            case {"response": str(message)}:
                return SUGGESTIONS.sub("", message).strip()
        raise ServiceError("OpenHands sent an unexpected last message")

    def failure(self, conversation_id: str, since: datetime) -> str:
        # The latest, because one about a plugin that didn't load can come before it
        params: dict[str, str | int] = {
            "kind": "ConversationErrorEvent",
            "sort_order": "TIMESTAMP_DESC",
            "limit": 1,
            "timestamp__gte": since.isoformat(),
        }
        path = f"{CONVERSATIONS}/{conversation_id}/events/search"
        match self._call("GET", path, params=params):
            case {"items": []}:
                return ""
            case {"items": [{"code": str(code), "detail": str(detail)}]}:
                return detail.strip() or code
        raise ServiceError("OpenHands sent an unexpected error event")
