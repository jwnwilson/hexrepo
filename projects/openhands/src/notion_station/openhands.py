"""Starts, checks and stops sessions in OpenHands."""

from typing import Any

import httpx

from harness.agent_profile import NAME, PROFILES
from notion_station.calls import NotFound, ServiceError, call

CONVERSATIONS = "/api/conversations"


class Agent:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def _call(self, method: str, path: str, **options: Any) -> Any:
        return call(self._client, "OpenHands", method, path, **options)

    def profile_id(self) -> str:
        for profile in self._call("GET", PROFILES)["profiles"]:
            if profile["name"] == NAME:
                return str(profile["id"])
        raise ServiceError("OpenHands isn't set up for Claude: run make claude-login")

    def status(self, conversation_id: str) -> str | None:
        try:
            session = self._call("GET", f"{CONVERSATIONS}/{conversation_id}")
        except NotFound:
            return None
        return str(session["execution_status"])

    def start(self, conversation_id: str, folder: str, prompt: str) -> None:
        body = {
            "conversation_id": conversation_id,
            "agent_profile_id": self.profile_id(),
            "workspace": {"kind": "LocalWorkspace", "working_dir": folder},
            "initial_message": {
                "role": "user",
                "content": [{"type": "text", "text": prompt}],
            },
        }
        self._call("POST", CONVERSATIONS, json=body)

    def stop(self, conversation_id: str) -> None:
        # "pause" would let the current step finish, which can be the whole task
        self._call("POST", f"{CONVERSATIONS}/{conversation_id}/interrupt")

    def last_message(self, conversation_id: str) -> str:
        path = f"{CONVERSATIONS}/{conversation_id}/agent_final_response"
        return str(self._call("GET", path)["response"]).strip()
