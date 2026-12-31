"""The publisher's calls to GitHub's API.

What GitHub answers never reaches the agent or the log. The log has the status,
and the number that GitHub gives each request.
"""

import base64
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from harness.github_token import API_URL
from sandbox_github.domain.models import PullRequest, Refused
from sandbox_github.domain.rules import check_branch

MAIN = "main"
MEDIA_BRANCH = "pr-media"
MEDIA_ATTEMPTS = 3
# A new token, a pause or a newer state can change these, as for any 5xx
CAN_PASS = frozenset({401, 403, 409, 429})
JSON_TYPE = "application/vnd.github+json"
# The only type that gives the sha of a file over 1 MB
OBJECT_TYPE = "application/vnd.github.object+json"
MARK_READY = """mutation($id: ID!) {
  markPullRequestReadyForReview(input: {pullRequestId: $id}) { clientMutationId }
}"""

logger = logging.getLogger(__name__)


def _failed(what: str, why: str, can_pass: bool = False) -> Refused:
    """Only says to try again if that can help."""
    advice = (
        "Try again, and tell the owner if it keeps happening."
        if can_pass
        else "Tell the owner."
    )
    return Refused(f"GitHub couldn't {what}: {why}. {advice}")


@contextmanager
def _reading(what: str) -> Iterator[None]:
    """For taking an answer apart, which may not be what was expected."""
    try:
        yield
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:
        logger.warning("Could not %s: odd answer, %s", what, type(error).__name__)
        raise _failed(what, "its answer made no sense") from None


def _text(value: Any) -> str:
    """So that a missing value never becomes the text "None"."""
    if not isinstance(value, str) or not value:
        raise TypeError("not text")
    return value


def _pull_request(pull: Any) -> PullRequest:
    return PullRequest(
        number=int(pull["number"]),
        node_id=_text(pull["node_id"]),
        url=_text(pull["html_url"]),
        is_draft=bool(pull["draft"]),
    )


@dataclass(frozen=True)
class GitHub:
    """One repository's pull requests, and the images on its pr-media branch."""

    client: httpx.Client
    full_name: str
    token: Callable[[], str] = field(repr=False)

    def find_open(self, branch: str) -> PullRequest | None:
        what = "look for the pull request"
        # Naming the owner leaves out forks, where anyone can use the same branch
        owner = self.full_name.split("/")[0]
        params = {"head": f"{owner}:{branch}", "base": MAIN, "state": "open"}
        response = self._send("GET", self._url("pulls"), what, params=params)
        with _reading(what):
            found = response.json()
            if not isinstance(found, list):
                raise TypeError("not a list")
            if not found:
                return None
            # The token can change any pull request, so the filter isn't enough.
            # Others only, and there is no saying whether ours exists
            ours = [pull for pull in found if self._is_ours(pull, branch)]
            if not ours:
                raise ValueError("only other pull requests")
            return _pull_request(ours[0])

    def _is_ours(self, pull: Any, branch: str) -> bool:
        """From this branch of this repository, not a fork, and to main."""
        head = pull["head"]
        home = head["repo"] or {}  # None once a fork is deleted
        # GitHub ignores case in this name, but not in a branch's
        is_home = str(home.get("full_name")).lower() == self.full_name.lower()
        return head["ref"] == branch and is_home and pull["base"]["ref"] == MAIN

    def create(self, branch: str, title: str, body: str, is_draft: bool) -> PullRequest:
        what = "open the pull request"
        wanted = {
            "head": check_branch(branch),  # Again here, because this is what opens
            "base": MAIN,
            "title": title,
            "body": body,
            "draft": is_draft,
        }
        response = self._send("POST", self._url("pulls"), what, json=wanted)
        with _reading(what):
            return _pull_request(response.json())

    def update(self, pull: PullRequest, title: str, body: str) -> None:
        url = self._url(f"pulls/{pull.number}")
        wanted = {"title": title, "body": body}
        self._send("PATCH", url, "update the pull request", json=wanted)

    def mark_ready(self, pull: PullRequest) -> None:
        """Only GraphQL can do this."""
        what = "mark the pull request ready"
        query = {"query": MARK_READY, "variables": {"id": pull.node_id}}
        response = self._send("POST", f"{API_URL}/graphql", what, json=query)
        with _reading(what):
            answer = response.json()
            # A failure is a 200 too
            if answer.get("errors"):
                logger.warning("Could not %s: it reported an error", what)
                raise _failed(what, "it reported an error")
            if not answer["data"]["markPullRequestReadyForReview"]:
                raise ValueError("nothing was marked")

    def add(self, path: str, content: bytes) -> str:
        """Add or replace a file on pr-media, and return the commit that has it."""
        what = "add the image"
        url = self._url(f"contents/{quote(path)}")
        wanted = {
            "message": f"chore: add images for {path.rsplit('/', 1)[0]}",
            "content": base64.b64encode(content).decode(),
            "branch": MEDIA_BRANCH,
        }
        for _ in range(MEDIA_ATTEMPTS):
            sha = self._sha(url, what)
            replaced = {"sha": sha} if sha else {}
            response = self._send(
                "PUT", url, what, allowed=httpx.codes.CONFLICT, json=wanted | replaced
            )
            if response.status_code != httpx.codes.CONFLICT:
                with _reading(what):
                    return _text(response.json()["commit"]["sha"])
            self._log(what, response)
        why = "other changes to the images kept getting there first"
        raise _failed(what, why, can_pass=True)

    def _sha(self, url: str, what: str) -> str:
        """The file's on pr-media, which replacing it needs, or "" if it is new."""
        response = self._send(
            "GET",
            url,
            what,
            allowed=httpx.codes.NOT_FOUND,
            accept=OBJECT_TYPE,
            params={"ref": MEDIA_BRANCH},
        )
        if response.status_code == httpx.codes.NOT_FOUND:
            return ""
        with _reading(what):
            return _text(response.json()["sha"])

    def _url(self, rest: str) -> str:
        return f"{API_URL}/repos/{self.full_name}/{rest}"

    def _send(
        self,
        method: str,
        url: str,
        what: str,
        allowed: int | None = None,
        accept: str = JSON_TYPE,
        **options: Any,
    ) -> httpx.Response:
        """A successful answer, or one with the `allowed` status."""
        headers = {"Accept": accept, "Authorization": f"Bearer {self.token()}"}
        try:
            response = self.client.request(
                method,
                url,
                headers=headers,
                # A redirect could send the token's request somewhere else
                follow_redirects=False,
                **options,
            )
        except httpx.HTTPError as error:
            # Only the type, because the text can quote the request's headers
            logger.warning("Could not %s: %s", what, type(error).__name__)
            raise _failed(what, "it didn't answer", can_pass=True) from None
        status = response.status_code
        if not response.is_success and status != allowed:
            self._log(what, response)
            can_pass = response.is_server_error or status in CAN_PASS
            raise _failed(what, f"it answered {status}", can_pass)
        return response

    def _log(self, what: str, response: httpx.Response) -> None:
        """Never the body, which can quote what was sent."""
        logger.warning(
            "Could not %s: status %s, request %r",
            what,
            response.status_code,
            response.headers.get("x-github-request-id"),
        )
