"""Approves pull requests for the task boards.

In a container of its own beside OpenHands' board, because it holds the key that
approves. Only the two boards can reach it. See `domain/approval_desk.py`.
"""

import logging
from collections.abc import Callable
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Annotated
from uuid import UUID

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from harness_helper.adaptor.github import API_URL, GitHubPullRequests
from harness_helper.adaptor.github_approver import (
    ApproverSettings,
    GitHubApprover,
)
from harness_helper.adaptor.github_approver import (
    read_settings as read_approver_settings,
)
from harness_helper.adaptor.notion import NotionBoard
from harness_helper.domain.approval_desk import ApprovalDesk, NotApproved
from harness_helper.domain.approvals import NAME
from harness_helper.domain.errors import ServiceError
from harness_helper.domain.models import PullOffer
from harness_helper.domain.pull_desk import PullDesk
from harness_helper.interactor.board_server import (
    SETTINGS_FOLDER,
    Settings,
    read_settings,
)
from harness_helper.interactor.connections import notion_client

PORT = 8011
APPROVER_FOLDER = Path("/etc/approver")
TIMEOUT_SECONDS = 5  # For each call
# Nothing is approved after this. With the call that approves, it is less than the
# boards wait, so what they gave up on doesn't happen later
GIVE_UP_SECONDS = 6

logger = logging.getLogger(__name__)


class Task(BaseModel):
    id: UUID


class Consent(BaseModel):
    commit: Annotated[str, Field(min_length=1, max_length=64)]
    email: Annotated[str, Field(max_length=320)] | None


class Approval(Task, Consent):
    pass


class Pull(BaseModel):
    number: Annotated[int, Field(ge=1, lt=1_000_000_000)]


class PullApproval(Pull, Consent):
    pass


def create_app(desk: Callable[[], ApprovalDesk]) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    approving = Lock()

    @app.get("/approvals/health")
    async def health() -> dict[str, object]:
        return {}

    @app.post("/approvals/look")
    def look(task: Task) -> dict[str, object]:
        return _answer(lambda: {"offer": asdict(desk().look(str(task.id)))})

    @app.post("/approvals/approve")
    def approve(asked: Approval) -> dict[str, object]:
        end = monotonic() + GIVE_UP_SECONDS

        def act() -> dict[str, object]:
            desk().approve(
                str(asked.id), asked.commit, asked.email, lambda: monotonic() >= end
            )
            return {}

        # One at a time, so that a second click sees what the first one did
        with approving:
            return _answer(act)

    @app.post("/approvals/pulls")
    def pulls() -> dict[str, object]:
        return _answer(lambda: _shown(*PullDesk(desk()).pulls()))

    @app.post("/approvals/pulls/look")
    def look_at(pull: Pull) -> dict[str, object]:
        return _answer(lambda: _shown(PullDesk(desk()).look_at(pull.number)))

    @app.post("/approvals/pulls/approve")
    def approve_pull(asked: PullApproval) -> dict[str, object]:
        end = monotonic() + GIVE_UP_SECONDS

        def act() -> dict[str, object]:
            return _shown(
                PullDesk(desk()).approve(
                    asked.number, asked.commit, asked.email, lambda: monotonic() >= end
                )
            )

        with approving:
            return _answer(act)

    return app


def _shown(*pulls: PullOffer) -> dict[str, object]:
    return {"pulls": [asdict(pull) for pull in pulls]}


def _answer(act: Callable[[], dict[str, object]]) -> dict[str, object]:
    try:
        return act()
    except NotApproved as error:
        return {"refused": str(error)}
    except ServiceError as error:
        logger.warning("An approval request failed. %s", error)
    except (KeyError, IndexError, TypeError, ValueError, StopIteration) as error:
        logger.warning("Unexpected response: %s", type(error).__name__)
    raise HTTPException(503)


@lru_cache(maxsize=1)
def desk_for(notion: Settings, approver: ApproverSettings | None) -> ApprovalDesk:
    """Kept, so that its token and connections are used again."""
    client = notion_client(notion.token, TIMEOUT_SECONDS)
    board = NotionBoard(client, notion.database_id, notion.view_id, NAME)
    github = httpx.Client(base_url=API_URL, timeout=TIMEOUT_SECONDS)
    if approver is None:
        # Never asked anything
        nothing = GitHubPullRequests(github, "", lambda: "")
        return ApprovalDesk(board, nothing, None, "")
    app = GitHubApprover(github, approver, lambda: pulls.repository())
    pulls = GitHubPullRequests(github, approver.repository, app.token)
    return ApprovalDesk(board, pulls, app, approver.owner)


def desk_from(notion_folder: Path, approver_folder: Path) -> ApprovalDesk:
    """Reads the settings each time, so that new ones need no restart."""
    notion = read_settings(notion_folder)
    if notion is None:
        raise ServiceError("Notion isn't set up")
    return desk_for(notion, read_approver_settings(approver_folder))


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    app = create_app(lambda: desk_from(SETTINGS_FOLDER, APPROVER_FOLDER))
    # Only pods can reach it, and the network policy only lets the boards in
    uvicorn.run(app, host="0.0.0.0", port=PORT, access_log=False, server_header=False)


if __name__ == "__main__":
    main()
