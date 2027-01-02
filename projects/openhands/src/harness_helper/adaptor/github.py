"""Finds, checks and merges the pull request for a task.

Asks GitHub, instead of trusting what the agent says.
"""

from collections.abc import Callable, Iterator
from functools import cached_property
from itertools import count, takewhile
from pathlib import Path
from typing import Any

import httpx

from harness_helper.adaptor.http import call
from harness_helper.domain.errors import NotFound, Refused, ServiceError
from harness_helper.domain.models import Checks, PullRequest

API_URL = "https://api.github.com"
PAGE_SIZE = 100  # GitHub's maximum
ACTIONS = "github-actions"
# The second GitHub App, which only records what the owner approved on a task. No
# agent gets its key. If you give yours a different name, change it here
APPROVER_SLUG = "noel-hexrepo-approver"
APPROVER_LOGIN = f"{APPROVER_SLUG}[bot]"
MARK_READY = (
    "mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) "
    "{ clientMutationId } }"
)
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
        title=pull["title"],
    )


def token_in(path: Path) -> Callable[[], str]:
    """Read each time, because it is replaced every hour."""

    def read() -> str:
        try:
            return path.read_text().strip()
        except OSError as error:
            raise ServiceError(
                f"Cannot read the GitHub token: {type(error).__name__}"
            ) from None

    return read


class GitHubPullRequests:
    def __init__(
        self, client: httpx.Client, name: str, token: Callable[[], str]
    ) -> None:
        self._client = client
        self._name = name
        self._token = token

    def _call(self, method: str, path: str, **options: Any) -> Any:
        headers = {"Authorization": f"Bearer {self._token()}"}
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
        return _pull_request(pull) if self._is_ours(pull) else None

    def open(self) -> tuple[PullRequest, ...]:
        """All that are open, unless they come from a fork."""
        found = self._all(f"{self._path}/pulls")  # Without a state, only those
        return tuple(_pull_request(pull) for pull in found if self._is_ours(pull))

    def _is_ours(self, pull: Any) -> bool:
        home = pull["head"]["repo"] or {}  # None once a fork is deleted
        return bool(home.get("full_name") == self._full_name)

    def is_approved(self, pull: PullRequest) -> bool:
        """Whether the owner's last word was to approve exactly this commit."""
        return bool(self.approvals(pull))

    def approvals(self, pull: PullRequest) -> tuple[str, ...]:
        """What each approval of this commit says that nothing took back since."""
        verdicts = [
            review
            for review in self._all(f"{self._path}/pulls/{pull.number}/reviews")
            if review["state"] != "COMMENTED"
            and (review["author_association"] == "OWNER" or _is_by_approver(review))
        ]
        latest = takewhile(
            lambda review: (
                review["state"] == "APPROVED" and review["commit_id"] == pull.head
            ),
            reversed(verdicts),
        )
        return tuple(review["body"] or "" for review in latest)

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

    def mark_ready(self, pull: PullRequest) -> None:
        """Only GitHub's other API can do this. It answers 200 for errors too."""
        found = self._call("GET", f"{self._path}/pulls/{pull.number}")
        body = {"query": MARK_READY, "variables": {"id": found["node_id"]}}
        if self._call("POST", "/graphql", json=body).get("errors"):
            raise Refused(f"GitHub would not mark {pull.url} as ready")

    def close(self, pull: PullRequest) -> None:
        path = f"{self._path}/pulls/{pull.number}"
        self._call("PATCH", path, json={"state": "closed"})

    def merge(self, pull: PullRequest) -> None:
        # With the commit named, GitHub refuses if anything was pushed since
        body = {"sha": pull.head, "merge_method": "squash"}
        self._call("PUT", f"{self._path}/pulls/{pull.number}/merge", json=body)
