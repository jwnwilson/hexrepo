"""The command `approve-pr`, which approves a pull request when the owner asks an agent of
Pi Roam to, in the chat.

  approve-pr <number>            shows the pull request and its latest commit
  approve-pr <number> <commit>   approves that commit
"""

import re
import sys
from collections.abc import Sequence

from harness_helper.domain.approval_desk import CODE_CHANGED, NotApproved
from harness_helper.domain.errors import ServiceError
from harness_helper.domain.interfaces import Desk
from harness_helper.domain.models import PullOffer

COMMIT = re.compile(r"[0-9a-f]{7,40}")
DOWN = (
    "The approval service, GitHub or Notion didn't answer. The owner can always approve "
    "and merge on GitHub."
)
UNSURE = (
    f"{DOWN} This approval may still have worked, so run approve-pr <number> before you "
    "try again."
)


def approve_pr(desk: Desk, args: Sequence[str]) -> int:
    """Returns the command's exit code."""
    number = args[0].removeprefix("#") if args else ""
    commits = args[1:]
    is_number = re.fullmatch(r"[1-9][0-9]{0,8}", number)
    if not is_number or len(commits) > 1 or not all(map(COMMIT.fullmatch, commits)):
        print(__doc__, file=sys.stderr)
        return 2
    trouble = DOWN
    try:
        pull = desk.look_at(int(number))
        if not commits:
            _show(pull)
            return 0
        commit = pull.offer.commit
        if commit is None:
            raise NotApproved(pull.offer.hint)
        if not commit.startswith(commits[0]):
            raise NotApproved(CODE_CHANGED)
        trouble = UNSURE
        _show(desk.approve_pull(pull.number, commit, None))
    except NotApproved as error:
        print(f"Not approved. {error}", file=sys.stderr)
        return 1
    except ServiceError as error:
        print(f"{trouble} ({error})", file=sys.stderr)
        return 1
    return 0


def _show(pull: PullOffer) -> None:
    print(f"#{pull.number} {pull.title}\n{pull.url}\n{pull.offer.hint}")
    if pull.offer.is_open:
        print(f"To approve it: approve-pr {pull.number} {pull.offer.commit}")
