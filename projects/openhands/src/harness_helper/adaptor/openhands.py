"""Starts, checks and stops sessions in OpenHands."""

import logging
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any

import httpx

from harness.agent_profile import PROFILES
from harness_helper.adaptor.http import call
from harness_helper.domain.errors import Busy, Full, NotFound, ServiceError
from harness_helper.domain.models import Notice, Task

# Replies that only the OpenHands chat shows. See infra/agent/CLAUDE.md.
HIDDEN = r"<!-- suggestions: (?:(?!-->).)*-->"
SUGGESTIONS = re.compile(rf"^[ \t]*{HIDDEN}[ \t]*(?:\n|\Z)|{HIDDEN}\s*\Z", re.MULTILINE)
CONVERSATIONS = "/api/conversations"
# Claude Code's errors are also sent as its last message
ERROR_MESSAGE = "ACP error: "
# These don't stop an agent
WARNINGS = frozenset({"PluginLoadError", "MarketplaceLoadError"})
ERRORS_READ = 10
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

    def is_sandbox_only(self, project: str) -> bool:
        """Never, because it has no projects of its own."""
        return False

    def has_free_sandbox(self) -> bool:
        """Always, because its agents start sandboxes themselves, and a new one
        replaces the oldest."""
        return True

    def show_waiting(self, tasks: Sequence[Task]) -> None:
        """Nothing to do, because none ever waits."""

    def release(self, conversation_id: str) -> None:
        """Nothing to do, for the same reason."""

    def start(
        self,
        conversation_id: str,
        folder: str,
        prompt: str,
        title: str,
        project: str,
        *,
        needs_sandbox: bool = False,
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

    def notify(self, notice: Notice) -> None:
        """Nothing to do: it has no inbox, so the comment on the task has to do."""

    def last_message(self, conversation_id: str) -> str:
        path = f"{CONVERSATIONS}/{conversation_id}/agent_final_response"
        match self._call("GET", path):
            case {"response": str(message)}:
                if message.startswith(ERROR_MESSAGE):
                    return ""  # `failure` gives it
                return SUGGESTIONS.sub("", message).strip()
        raise ServiceError("OpenHands sent an unexpected last message")

    def failure(self, conversation_id: str, since: datetime | None) -> str:
        params: dict[str, str | int] = {
            "kind": "ConversationErrorEvent",
            "sort_order": "TIMESTAMP_DESC",
            "limit": ERRORS_READ,
        }
        if since:
            params = {**params, "timestamp__gte": since.isoformat()}
        path = f"{CONVERSATIONS}/{conversation_id}/events/search"
        try:
            events = self._call("GET", path, params=params)["items"]
            found = (event for event in events if event["code"] not in WARNINGS)
            latest = next(found, None)
            return (latest["detail"].strip() or str(latest["code"])) if latest else ""
        except (KeyError, TypeError, AttributeError):
            raise ServiceError("OpenHands sent an unexpected error event") from None
