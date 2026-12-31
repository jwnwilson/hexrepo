"""The publisher's own copy of the repository, and the only code that pushes.

Git runs in this folder alone, never in one the agent can write to. The service
writes a bundle to a file of its own, so only the bytes in it are the agent's.
One publish runs at a time.
"""

import base64
import logging
import os
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Callable
from contextlib import suppress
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
MAX_DISK = 200 * 1024 * 1024  # A fresh copy of hexrepo takes 30 MB
# Tidying up in the background would leave the group, and outlive a timeout
IN_FOREGROUND = ("-c", "gc.autoDetach=false", "-c", "maintenance.autoDetach=false")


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


def _check_header(bundle: str) -> None:
    try:
        with open(bundle, "rb") as file:
            header = file.readline(len(BUNDLE_HEADERS[0]))
    except OSError as error:
        logger.warning("Could not read a bundle: %r", error)
        raise Refused(f"The bundle couldn't be read: {type(error).__name__}.") from None
    if header not in BUNDLE_HEADERS:
        raise Refused("That file isn't a Git bundle.")


def _kill_group(process: subprocess.Popen[str]) -> None:
    """Git and everything it started. Returns once they have let go of its output."""
    with suppress(ProcessLookupError):  # It had already stopped
        os.killpg(process.pid, signal.SIGKILL)
    process.communicate()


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


def discard(folder: Path) -> None:
    """Delete the copy, which the next publish fetches again.

    Never while one is running.
    """
    if folder.exists():
        shutil.rmtree(folder)


def discard_if_large(folder: Path) -> None:
    """Refused bundles leave their objects behind, which would fill the disk."""
    used = sum(path.lstat().st_size for path in folder.rglob("*"))
    if used > MAX_DISK:
        logger.warning("Starting from a fresh copy: %s bytes were used", used)
        discard(folder)


class _TooLong(Refused):
    """Git was stopped, so what it was doing may be half done."""


@dataclass(frozen=True)
class GitRepository:
    folder: Path
    url: str
    token: Callable[[], str] = field(repr=False)

    def publish(self, branch: str, bundle: str) -> str:
        """Push the bundle's branch, never by force, and return its new commit."""
        check_branch(branch)  # Again here, because this is what pushes
        self._remove_locks()
        self._create()
        token = self.token()
        exists = self._fetch_github(branch, token)
        incoming = f"refs/incoming/{branch}"
        try:
            self._take(branch, bundle)
            commit = self._check(branch, exists)
            self._push(branch, commit, token)
        finally:
            self._forget(incoming)
        return commit

    def _git(
        self, *arguments: str, token: str = "", folder: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        """The token is only for commands that talk to GitHub."""
        command = ["git", "--git-dir=.", *IN_FOREGROUND, *arguments]
        with subprocess.Popen(
            command,
            cwd=folder or self.folder,
            env=_environment(token),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=True,  # A group of its own, to stop all of it
        ) as process:
            try:
                stdout, stderr = process.communicate(timeout=GIT_SECONDS)
            except subprocess.TimeoutExpired:
                logger.warning("Git took over %s seconds", GIT_SECONDS)
                raise _TooLong("Git took too long. Try again.") from None
            finally:
                if process.returncode is None:
                    _kill_group(process)
        return subprocess.CompletedProcess(
            command,
            process.returncode,
            _without(token, stdout),
            _without(token, stderr),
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

    def _remove_locks(self) -> None:
        """A killed Git leaves its locks. No other publish is running to own one."""
        for lock in self.folder.rglob("*.lock"):
            logger.warning("Removing a lock left behind: %s", lock.name)
            lock.unlink(missing_ok=True)

    def _create(self) -> None:
        """Every time, because it also mends a copy that was half deleted."""
        self.folder.mkdir(parents=True, exist_ok=True)
        self._run("init", "--quiet", "--bare", failure="Publishing couldn't start.")

    def _remote_head(self, branch: str, token: str) -> str:
        """The branch's commit on GitHub, or "" if it has no such branch."""
        name = f"refs/heads/{branch}"
        failure = "GitHub couldn't be read. Try again."
        listed = self._run("ls-remote", self.url, name, token=token, failure=failure)
        # The pattern also matches longer names that end the same way
        for line in listed.splitlines():
            commit, _, ref = line.partition("\t")
            if ref == name:
                return commit
        return ""

    def _fetch_github(self, branch: str, token: str) -> bool:
        """Fetch main, and the branch if GitHub has it. Says whether it does."""
        failure = "GitHub couldn't be read. Try again."
        fetch = ("fetch", "--no-tags", self.url)
        self._run(*fetch, f"+refs/heads/main:{MAIN}", token=token, failure=failure)
        exists = bool(self._remote_head(branch, token))
        if exists:
            ref = f"+refs/heads/{branch}:{THEIRS}"
            self._run(*fetch, ref, token=token, failure=failure)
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
            _check_header(bundle)
            unpacked = scratch / "unpacked"
            unpacked.mkdir()
            unreadable = "The bundle couldn't be read."
            self._run("init", "--quiet", "--bare", folder=unpacked, failure=unreadable)
            # The bundle leaves out what main already has
            alternates = unpacked / "objects/info/alternates"
            alternates.write_text(f"{self.folder.resolve() / 'objects'}\n")
            self._run(
                *("fetch", "--no-tags", os.path.abspath(bundle)),
                f"{name}:{incoming}",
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
        failure = "The new commits couldn't be checked."
        if self._run("cat-file", "-t", incoming, failure=failure) != "commit":
            raise Refused(f"{branch} in the bundle isn't a commit.")
        if not self._merge_base(MAIN, incoming):
            raise Refused(f"{branch} doesn't build on the repository's main branch.")
        # Or it would bring back a branch that was merged and deleted
        if self._merge_base("--is-ancestor", incoming, MAIN):
            raise Refused("This is already in main. Run git fetch origin.")
        if exists and not self._merge_base("--is-ancestor", THEIRS, incoming):
            raise _behind(branch)
        return self._run("rev-parse", incoming, failure=failure)

    def _merge_base(self, *arguments: str) -> bool:
        """Git's exit code 1 means no. Any other but 0 means it couldn't tell."""
        done = self._git("merge-base", *arguments)
        if done.returncode not in (0, 1):
            logger.warning("merge-base failed: %r", done.stderr)
            reason = done.stderr[-MAX_REASON:].strip()
            raise Refused(f"The new commits couldn't be checked. {reason}")
        return done.returncode == 0

    def _push(self, branch: str, commit: str, token: str) -> None:
        refspec = f"refs/incoming/{branch}:refs/heads/{branch}"
        push = ("push", "--no-follow-tags", self.url, refspec)
        try:
            pushed = self._git(*push, token=token)
        except _TooLong as error:
            refusal: Refused = error
        else:
            if pushed.returncode == 0:
                return
            logger.warning("The push of %s failed: %r", branch, pushed.stderr)
            refusal = _why_not_pushed(branch, pushed.stderr[-MAX_REASON:].strip())
        if not self._arrived(branch, commit, token):
            raise refusal

    def _arrived(self, branch: str, commit: str, token: str) -> bool:
        """A push that was stopped or cut off may have arrived all the same."""
        try:
            return self._remote_head(branch, token) == commit
        except Exception as error:  # noqa: BLE001
            # Not even whether Git can start is sure here
            logger.warning("Could not check a push: %s", type(error).__name__)
            raise Refused(
                f"The push didn't finish, and GitHub couldn't be asked whether it "
                f"arrived. {branch} may have been published: check it on GitHub."
            ) from None

    def _forget(self, ref: str) -> None:
        """Clean up, without ever replacing the publish's own result."""
        try:
            done = self._git("update-ref", "-d", ref)
        except Exception as error:  # noqa: BLE001
            logger.warning("Could not clean up %s: %s", ref, type(error).__name__)
            return
        if done.returncode != 0:
            logger.warning("Could not clean up %s: %r", ref, done.stderr)
