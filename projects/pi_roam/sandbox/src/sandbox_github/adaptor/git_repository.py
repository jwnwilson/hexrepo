"""The publisher's own copy of the repository, and the only code that pushes.

Git runs in this folder alone, never in one the agent can write to. A bundle is
copied here before Git sees it, so the agent can't swap it afterwards.
"""

import base64
import logging
import os
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sandbox_github.domain.models import Refused
from sandbox_github.domain.rules import check_branch

GIT_SECONDS = 120
MAIN = "refs/github/main"
THEIRS = "refs/github/branch"
# Anything else Git reads as a repository, such as a "gitdir:" file
BUNDLE_HEADERS = (b"# v2 git bundle\n", b"# v3 git bundle\n")
WORKFLOW_REFUSAL = "refusing to allow a GitHub App to create or update workflow"
BEHIND_REFUSALS = ("non-fast-forward", "fetch first")
MAX_REASON = 1000

logger = logging.getLogger(__name__)


def _environment(token: str) -> dict[str, str]:
    """Nothing of this process but PATH, so no setting or secret reaches Git."""
    environment = {
        "PATH": os.environ.get("PATH", os.defpath),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    if not token:
        return environment
    # Here and not in an argument, which other processes can read
    return environment | {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraHeader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {_encoded(token)}",
    }


def _encoded(token: str) -> str:
    return base64.b64encode(f"x-access-token:{token}".encode()).decode()


def _without(token: str, text: str) -> str:
    if not token:
        return text
    return text.replace(token, "***").replace(_encoded(token), "***")


def _open_plain(path: str, flags: int) -> int:
    # Don't follow a link, and don't wait for a pipe's other end
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def _copy_bundle(bundle: str, copy: Path) -> None:
    try:
        with open(bundle, "rb", opener=_open_plain) as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise Refused("The bundle must be a plain file.")
            header = source.readline(len(BUNDLE_HEADERS[0]))
            if header not in BUNDLE_HEADERS:
                raise Refused("That file isn't a Git bundle.")
            with copy.open("wb") as target:
                target.write(header)
                shutil.copyfileobj(source, target)
    except OSError as error:
        logger.warning("Could not copy a bundle: %r", error)
        raise Refused(f"The bundle couldn't be read: {type(error).__name__}.") from None


def _behind(branch: str) -> Refused:
    return Refused(
        f"{branch} has commits on GitHub that yours doesn't. Run "
        f"`git fetch origin {branch}`, rebase or merge, and publish again."
    )


def _why_not_pushed(branch: str, said: str) -> Refused:
    if WORKFLOW_REFUSAL in said:
        return Refused(
            "This changes .github/workflows, which only the owner can push. Ask them."
        )
    if any(words in said for words in BEHIND_REFUSALS):
        return _behind(branch)
    return Refused(f"GitHub refused the push: {said}")


@dataclass(frozen=True)
class GitRepository:
    folder: Path
    url: str
    token: Callable[[], str] = field(repr=False)

    def publish(self, branch: str, bundle: str) -> str:
        """Push the bundle's branch, never by force, and return its new commit."""
        check_branch(branch)  # Again here, because this is what pushes
        self._create()
        token = self.token()
        exists = self._fetch_github(branch, token)
        incoming = f"refs/incoming/{branch}"
        try:
            self._take(branch, bundle)
            commit = self._check(branch, exists)
            pushed = self._git(
                *("push", "--no-follow-tags", self.url),
                f"{incoming}:refs/heads/{branch}",
                token=token,
            )
            if pushed.returncode != 0:
                logger.warning("The push of %s failed: %r", branch, pushed.stderr)
                raise _why_not_pushed(branch, pushed.stderr[-MAX_REASON:].strip())
        finally:
            self._git("update-ref", "-d", incoming)
        return commit

    def _git(
        self, *arguments: str, token: str = "", folder: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        """The token is only for commands that talk to GitHub."""
        try:
            done = subprocess.run(
                ["git", "--git-dir=.", *arguments],
                cwd=folder or self.folder,
                env=_environment(token),
                capture_output=True,
                text=True,
                errors="replace",
                timeout=GIT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            logger.warning("Git took over %s seconds", GIT_SECONDS)
            raise Refused("Git took too long. Try again.") from None
        return subprocess.CompletedProcess(
            done.args,
            done.returncode,
            _without(token, done.stdout),
            _without(token, done.stderr),
        )

    def _run(
        self,
        *arguments: str,
        failure: str,
        token: str = "",
        folder: Path | None = None,
    ) -> str:
        done = self._git(*arguments, token=token, folder=folder)
        if done.returncode != 0:
            logger.warning("%s %r", failure, done.stderr)
            raise Refused(f"{failure} {done.stderr[-MAX_REASON:].strip()}")
        return done.stdout.strip()

    def _create(self) -> None:
        if (self.folder / "HEAD").exists():
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        self._run("init", "--quiet", "--bare", failure="Publishing couldn't start.")

    def _fetch_github(self, branch: str, token: str) -> bool:
        """Fetch main, and the branch if GitHub has it. Says whether it does."""
        failure = "GitHub couldn't be read. Try again."
        fetch = ("fetch", "--no-tags", self.url)
        self._run(*fetch, f"+refs/heads/main:{MAIN}", token=token, failure=failure)
        name = f"refs/heads/{branch}"
        listed = self._run("ls-remote", self.url, name, token=token, failure=failure)
        # The pattern also matches longer names that end the same way
        exists = any(line.split("\t")[-1] == name for line in listed.splitlines())
        if exists:
            self._run(*fetch, f"+{name}:{THEIRS}", token=token, failure=failure)
        return exists

    def _take(self, branch: str, bundle: str) -> None:
        """Bring the bundle's branch in, with every new object checked.

        Git doesn't check what it reads from a bundle, so the bundle is unpacked
        in a throwaway repository and fetched from there.
        """
        name = f"refs/heads/{branch}"
        incoming = f"refs/incoming/{branch}"
        with tempfile.TemporaryDirectory(dir=self.folder, prefix="incoming-") as made:
            scratch = Path(made)
            _copy_bundle(bundle, scratch / "bundle")
            unpacked = scratch / "unpacked"
            unpacked.mkdir()
            unreadable = "The bundle couldn't be read."
            self._run("init", "--quiet", "--bare", folder=unpacked, failure=unreadable)
            # The bundle leaves out what main already has
            alternates = unpacked / "objects/info/alternates"
            alternates.write_text(f"{self.folder.resolve() / 'objects'}\n")
            self._run(
                *("fetch", "--no-tags", "../bundle", f"{name}:{incoming}"),
                folder=unpacked,
                failure=f"The bundle has no usable {branch}. Make it with "
                f"`git bundle create <file> origin/main..{branch}`.",
            )
            self._run(
                *("-c", "transfer.fsckObjects=true", "fetch", "--no-tags"),
                f"./{scratch.name}/unpacked",
                f"+{incoming}:{incoming}",  # Ours, so one left behind may go
                failure="The bundle's commits were refused.",
            )

    def _check(self, branch: str, exists: bool) -> str:
        incoming = f"refs/incoming/{branch}"
        kind = self._git("cat-file", "-t", incoming).stdout.strip()
        if kind != "commit":
            raise Refused(f"{branch} in the bundle isn't a commit.")
        if self._git("merge-base", MAIN, incoming).returncode != 0:
            raise Refused(f"{branch} doesn't build on the repository's main branch.")
        if exists:
            ancestor = self._git("merge-base", "--is-ancestor", THEIRS, incoming)
            if ancestor.returncode != 0:
                raise _behind(branch)
        return self._git("rev-parse", incoming).stdout.strip()
