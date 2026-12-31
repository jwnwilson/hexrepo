"""Finds the pull request that a task is about.

That is the one the task links to, or else the latest from the task's own branch. The
owner may want one finished that already exists, on a branch with another name.
"""

import re

from harness_helper.domain.interfaces import PullRequests
from harness_helper.domain.models import PullRequest
from harness_helper.domain.rules import branch_name

LINK = re.compile(
    r"https://(?:www\.)?github\.com/([\w.-]+/[\w.-]+)/pull/([1-9][0-9]{0,8})(?:[/?#]\S*)?",
    re.ASCII | re.IGNORECASE,
)


def _parts(link: str | None) -> tuple[str, int] | None:
    """The repository and the number."""
    found = LINK.fullmatch((link or "").strip())
    return (found[1], int(found[2])) if found else None


def clean_link(link: str) -> str | None:
    """Without what comes after the number, or None if it is something else."""
    parts = _parts(link)
    return f"https://github.com/{parts[0]}/pull/{parts[1]}" if parts else None


def is_link_to(link: str | None, pull: PullRequest) -> bool:
    return (clean_link(link or "") or "").casefold() == pull.url.casefold()


def find_pull(
    pull_requests: PullRequests, page_id: str, link: str | None
) -> PullRequest | None:
    """The one to approve and merge. Also a linked one that was merged by hand, or the
    task's own one could be merged after it."""
    branch = branch_name(page_id)
    linked = _linked(pull_requests, link)
    # Of its own branch, the latest counts: the link can be to an older one
    is_other = linked is not None and linked.branch != branch
    return linked if is_other else pull_requests.latest(branch)


def pull_to_work_on(
    pull_requests: PullRequests, page_id: str, link: str | None
) -> PullRequest | None:
    """Leaves out a linked one that nothing can be added to, which can be from before
    the task was started again."""
    pull = find_pull(pull_requests, page_id, link)
    branch = branch_name(page_id)
    if pull and pull.branch != branch and not (pull.is_open and pull.is_for_main):
        return pull_requests.latest(branch)
    return pull


def _linked(pull_requests: PullRequests, link: str | None) -> PullRequest | None:
    parts = _parts(link)
    if parts is None or parts[0].casefold() != pull_requests.repository().casefold():
        return None
    return pull_requests.at(parts[1])
