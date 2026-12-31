"""What the rules need from a tool that runs agents, such as OpenHands."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class Tool:
    name: str
    conversation_url: str  # Without the slash and ID at the end
    work_folder: str


class Agent(Protocol):
    def status(self, conversation_id: str) -> str | None:
        """In OpenHands' words, or None if there is no such session."""

    def start(
        self, conversation_id: str, folder: str, prompt: str, title: str
    ) -> None: ...

    def send(self, conversation_id: str, text: str) -> None: ...

    def resume(self, conversation_id: str) -> None:
        """Runs the agent on messages that were saved but not answered."""

    def has_message(self, conversation_id: str, text: str, since: datetime) -> bool: ...

    def stop(self, conversation_id: str) -> None: ...

    def rename(self, conversation_id: str, title: str) -> None: ...

    def last_message(self, conversation_id: str) -> str: ...
