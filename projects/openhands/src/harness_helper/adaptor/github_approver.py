"""Records an approval on GitHub, as a second GitHub App.

GitHub doesn't let the App that opened a pull request approve it. No agent may get
this App's key, or it could approve its own work.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
import jwt

from harness.github_token import (
    TokenError,
    TokenRefused,
    build_app_jwt,
    fetch_installation_token,
)
from harness_helper.adaptor.http import call
from harness_helper.domain.errors import Refused, ServiceError
from harness_helper.domain.models import PullRequest

# The App also has write access to code, or GitHub wouldn't count its approvals. A
# token doesn't need that
PERMISSIONS: Mapping[str, str] = {"pull_requests": "write"}


@dataclass(frozen=True)
class ApproverSettings:
    app_id: str
    installation_id: str
    owner: str  # The only one who can approve, as a Notion user ID
    repository: str
    key: str = field(repr=False)


def read_settings(folder: Path) -> ApproverSettings | None:
    """None if they aren't there, because approving with a comment is optional."""
    files = (
        "settings/APPROVER_APP_ID",
        "settings/APPROVER_INSTALLATION_ID",
        "settings/APPROVER_OWNER",
        "settings/TASK_REPOSITORY",
        "key/approver-app.pem",
    )
    try:
        found = [(folder / file).read_text().strip() for file in files]
    except FileNotFoundError:
        return None
    except OSError as error:
        name = type(error).__name__
        raise ServiceError(f"Cannot read the approver's settings: {name}") from None
    return ApproverSettings(*found)


class GitHubApprover:
    """`repository` gives the full name, such as me/hexrepo."""

    def __init__(
        self,
        client: httpx.Client,
        settings: ApproverSettings,
        repository: Callable[[], str],
    ) -> None:
        self._client = client
        self._settings = settings
        self._repository = repository

    def verify(self) -> None:
        """Changes nothing, but fails if approving would."""
        self._token()

    def approve(self, pull: PullRequest, reason: str) -> None:
        path = f"/repos/{self._repository()}/pulls/{pull.number}/reviews"
        # On an older commit than the latest, it doesn't count
        review = {"commit_id": pull.head, "event": "APPROVE", "body": reason}
        headers = {"Authorization": f"Bearer {self._token()}"}
        call(self._client, "GitHub", "POST", path, headers=headers, json=review)

    def _token(self) -> str:
        """A new one each time, because approvals are rare."""
        app = self._settings
        try:
            app_jwt = build_app_jwt(app.app_id, app.key, datetime.now(UTC))
        except (ValueError, jwt.PyJWTError) as error:
            name = type(error).__name__
            raise Refused(f"Cannot use the approver's key: {name}") from None
        try:
            token = fetch_installation_token(
                app_jwt,
                app.installation_id,
                [app.repository],
                self._client,
                PERMISSIONS,
            )
        except TokenRefused as error:
            raise Refused(f"No token for the approver. {error}") from None
        except TokenError as error:
            raise ServiceError(f"No token for the approver. {error}") from None
        return token.value
