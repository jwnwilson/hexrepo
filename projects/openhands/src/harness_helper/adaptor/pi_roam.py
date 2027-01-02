"""Asks the Pi Roam plugin about its sessions."""

import json
import re
from collections.abc import Sequence
from datetime import datetime
from typing import TextIO

from harness_helper.adaptor.notion_markdown import safe_link
from harness_helper.domain.errors import NoSandbox, NotFound, ServiceError
from harness_helper.domain.models import Notice, Task

# The hidden line of suggested replies, which the chat shows as boxes. The same as adaptor/openhands.py, which
# reads it in OpenHands' replies: change both together. See projects/pi_roam/plugin/suggestions-text.ts.
HIDDEN = r"<!-- suggestions: (?:(?!-->).)*-->"
SUGGESTIONS = re.compile(rf"^[ \t]*{HIDDEN}[ \t]*(?:\n|\Z)|{HIDDEN}\s*\Z", re.MULTILINE)


class PiRoamAgent:
    def __init__(self, answers: TextIO, questions: TextIO) -> None:
        self._answers = answers
        self._questions = questions

    def _ask(self, question: str, conversation_id: str, **values: str) -> object:
        body = {"ask": question, "conversation": conversation_id, **values}
        self._questions.write(json.dumps(body) + "\n")
        self._questions.flush()
        try:
            answer = json.loads(self._answers.readline())
        except ValueError:
            raise ServiceError("Pi Roam sent an unexpected answer") from None
        match answer:
            case {"ok": str(text)}:
                # Notion can't be sent half an emoji, which a cut can leave
                return text.encode(errors="replace").decode()
            case {"ok": value}:
                return value
            case {"error": "not_found"}:
                raise NotFound("Pi Roam has no such session")
            case {"error": "no_sandbox"}:
                raise NoSandbox("No sandbox is free")
        raise ServiceError(f"Pi Roam could not answer: {question}")

    def status(self, conversation_id: str) -> str | None:
        status = self._ask("status", conversation_id)
        if status is None or isinstance(status, str):
            return status
        raise ServiceError("Pi Roam sent an unexpected status")

    def is_sandbox_only(self, project: str) -> bool:
        answer = self._ask("sandbox_only", "", project=project)
        if isinstance(answer, bool):
            return answer
        raise ServiceError("Pi Roam sent an unexpected answer about a project")

    def has_free_sandbox(self) -> bool:
        return self._ask("free_sandbox", "") is True

    def show_waiting(self, tasks: Sequence[Task]) -> None:
        waiting = [
            {
                "id": task.page_id,
                "name": task.name,
                # Nothing says when it was set to To Do, but that was an edit
                "since": int(task.edited_at.timestamp() * 1000),
            }
            for task in tasks
        ]
        self._ask("waiting", "", tasks=json.dumps(waiting))

    def release(self, conversation_id: str) -> None:
        self._ask("release", conversation_id)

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
        values = {
            "folder": folder,
            "text": prompt,
            "title": title,
            "project": project,
            "sandbox": "yes" if needs_sandbox else "",
        }
        self._ask("start", conversation_id, **values)

    def send(self, conversation_id: str, text: str) -> None:
        self._ask("send", conversation_id, text=text)

    def resume(self, conversation_id: str) -> None:
        """Nothing to do: Pi Roam always answers a message it has taken."""

    def has_message(self, conversation_id: str, text: str, since: datetime) -> bool:
        found = self._ask(
            "has_message", conversation_id, text=text, since=since.isoformat()
        )
        return found is True

    def stop(self, conversation_id: str) -> None:
        self._ask("stop", conversation_id)

    def rename(self, conversation_id: str, title: str) -> None:
        self._ask("rename", conversation_id, title=title)

    def notify(self, notice: Notice) -> None:
        self._ask(
            "notify",
            notice.conversation_id,
            title=notice.title,
            text=notice.text,
            owners="\n".join(notice.owners),
            task=safe_link(notice.task) or "",
            pull=safe_link(notice.pull_request) or "",
        )

    def last_message(self, conversation_id: str) -> str:
        message = self._ask("last_message", conversation_id)
        if isinstance(message, str):
            # Notion must not get the line, and the task's marker is read from what is left
            return SUGGESTIONS.sub("", message).strip()
        raise ServiceError("Pi Roam sent an unexpected last message")

    def failure(self, conversation_id: str, since: datetime | None) -> str:
        """Pi Roam only knows about the latest turn, so `since` isn't needed."""
        why = self._ask("failure", conversation_id)
        if isinstance(why, str):
            return why
        raise ServiceError("Pi Roam sent an unexpected failure")
