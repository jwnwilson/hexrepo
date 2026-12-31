"""Finds, checks and merges the pull request for a task.

Asks GitHub, instead of trusting what the agent says.
"""

from collections.abc import Iterator
from functools import cached_property
from itertools import count
from pathlib import Path
from typing import Any

import httpx

from harness_helper.adaptor.http import call
from harness_helper.domain.errors import NotFound, ServiceError
from harness_helper.domain.models import Checks, PullRequest

API_URL = "https://api.github.com"
PAGE_SIZE = 100  # GitHub's maximum
ACTIONS = "github-actions"
# The second GitHub App, which only records what the owner approved in Notion. No
# agent can use it. If you give yours a different name, change it here
APPROVER_SLUG = "noel-hexrepo-approver"
APPROVER_LOGIN = f"{APPROVER_SLUG}[bot]"
PASSED = frozenset({"success", "neutral", "skipped"})


def _is_by_approver(review: Any) -> bool:
    return (review["user"] or {}).get("login") == APPROVER_LOGIN  # None once deleted


def _pull_request(pull: Any) -> PullRequest:
    base = pull["base"]
    return PullRequest(
        number=pull["number"],
        url=pull["html_url"],
        head=pull["head"]["sha"],
        is_draft=pull["draft"],
        is_merged=pull["merged_at"] is not None,
        is_open=pull["state"] == "open",
        is_for_main=base["ref"] == base["repo"]["default_branch"],
        branch=pull["head"]["ref"],
    )


class GitHubPullRequests:
    def __init__(self, client: httpx.Client, name: str, token_path: Path) -> None:
        self._client = client
        self._name = name
        self._token_path = token_path

    def _call(self, method: str, path: str, **options: Any) -> Any:
        try:
            token = self._token_path.read_text().strip()
        except OSError as error:
            raise ServiceError(
                f"Cannot read the GitHub token: {type(error).__name__}"
            ) from None
        headers = {"Authorization": f"Bearer {token}"}
        return call(self._client, "GitHub", method, path, headers=headers, **options)

    def _all(self, path: str, key: str | None = None) -> Iterator[Any]:
        """Every page of a list, which some answers keep under a key."""
        for page in count(1):
            params = {"per_page": str(PAGE_SIZE), "page": str(page)}
            answer = self._call("GET", path, params=params)
            found = answer[key] if key else answer
            yield from found
            if len(found) < PAGE_SIZE:
                return

    @cached_property
    def _full_name(self) -> str:
        for repository in self._all("/installation/repositories", "repositories"):
            full_name = str(repository["full_name"])
            if full_name.split("/")[1] == self._name:
                return full_name
        raise ServiceError(f"The GitHub App cannot reach {self._name}")

    @property
    def _path(self) -> str:
        return f"/repos/{self._full_name}"

    def repository(self) -> str:
        return self._full_name

    def latest(self, branch: str) -> PullRequest | None:
        """The newest one, open or not."""
        # Naming the owner leaves out forks, where anyone can use the same branch
        owner = self._full_name.split("/")[0]
        params = {"head": f"{owner}:{branch}", "state": "all"}
        found = self._call("GET", f"{self._path}/pulls", params=params)
        return _pull_request(found[0]) if found else None

    def at(self, number: int) -> PullRequest | None:
        """The one with this number, unless it comes from a fork."""
        try:
            pull = self._call("GET", f"{self._path}/pulls/{number}")
        except NotFound:
            return None
        home = pull["head"]["repo"] or {}  # None once a fork is deleted
        is_ours = home.get("full_name") == self._full_name
        return _pull_request(pull) if is_ours else None

    def is_approved(self, pull: PullRequest) -> bool:
        """Whether the owner's last word was to approve exactly this commit."""
        verdicts = [
            review
            for review in self._all(f"{self._path}/pulls/{pull.number}/reviews")
            if review["state"] != "COMMENTED"
            and (review["author_association"] == "OWNER" or _is_by_approver(review))
        ]
        if not verdicts:
            return False
        last = verdicts[-1]
        return bool(last["state"] == "APPROVED" and last["commit_id"] == pull.head)

    def checks(self, pull: PullRequest) -> Checks:
        """GitHub's own rules don't ask for these to pass."""
        commit = f"{self._path}/commits/{pull.head}"
        # Read before the runs. A job that needs another only appears once that one
        # ends, but its suite stays open. Other apps can leave a suite open forever.
        suites = [
            suite["status"]
            for suite in self._all(f"{commit}/check-suites", "check_suites")
            if suite["app"]["slug"] == ACTIONS
        ]
        runs = tuple(self._all(f"{commit}/check-runs", "check_runs"))
        status = self._call("GET", f"{commit}/status")
        state = status["state"] if status["total_count"] else "success"
        done = [run for run in runs if run["status"] == "completed"]
        if state in {"failure", "error"} or any(
            run["conclusion"] not in PASSED for run in done
        ):
            return Checks.FAILED
        # Without any, they may not have appeared yet
        has_actions = bool(suites) and set(suites) == {"completed"}
        if not has_actions or not runs or len(done) < len(runs):
            return Checks.RUNNING
        if state != "success":
            return Checks.RUNNING
        return Checks.PASSED

    def merge(self, pull: PullRequest) -> None:
        # With the commit named, GitHub refuses if anything was pushed since
        body = {"sha": pull.head, "merge_method": "squash"}
        self._call("PUT", f"{self._path}/pulls/{pull.number}/merge", json=body)
