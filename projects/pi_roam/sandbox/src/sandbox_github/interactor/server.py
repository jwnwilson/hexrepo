"""The service that `open-pr` talks to, over a Unix socket.

A request is one line of JSON, then a file's bytes. The answer is one line,
{"ok": "<text to print>"} or {"error": "<text>"}. The agent controls everything
that arrives here, so nothing in it is trusted, and it only gets a fixed text or
one from Refused.
"""

import io
import json
import logging
import os
import signal
import socket
import socketserver
import sys
import tempfile
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import IO

import httpx

from harness.github_token import TokenError
from sandbox_github.adaptor.git_repository import (
    GitRepository,
    discard,
    discard_if_large,
)
from sandbox_github.adaptor.github import GitHub
from sandbox_github.domain.models import MediaRequest, PublishRequest, Refused
from sandbox_github.domain.publisher import Publisher
from sandbox_github.domain.rules import check_media, check_publish
from sandbox_github.interactor.tokens import (
    RETRY_SECONDS,
    refresh_read_token,
    repository,
    write_token_for,
)

READ_SECONDS = 4  # Between pieces of data
REQUEST_SECONDS = 30  # For all of them, or a slow sender could go on for days
GITHUB_SECONDS = 60  # Long enough to upload the largest image
MEGABYTE = 1024 * 1024
MAX_LINE = MEGABYTE  # The longest description, with every character escaped
MAX_BUNDLE = 100 * MEGABYTE
MAX_IMAGE = 10 * MEGABYTE
PIECE = 64 * 1024
SOCKET_UMASK = 0o117  # Leaves 0o660
BUNDLE_PREFIX = "bundle-"
FAILED = "Publishing failed. Try again, and tell the owner if it keeps happening."

logger = logging.getLogger(__name__)


class Incoming:
    """What one client sends, read in pieces and never waited for too long."""

    def __init__(self, connection: socket.socket) -> None:
        self._connection = connection
        self._deadline = time.monotonic() + REQUEST_SECONDS
        self._extra = b""  # The start of the file, when it came with the line

    def message(self) -> dict[str, object]:
        """The first line."""
        line = bytearray()
        while b"\n" not in (piece := self._piece(PIECE)):
            line += piece
            if len(line) > MAX_LINE:
                raise Refused("The request is too long. Shorten the description.")
        end, _, self._extra = piece.partition(b"\n")
        try:
            message = json.loads(line + end)
        # Brackets inside brackets, thousands deep, are a RecursionError
        except (ValueError, RecursionError):
            raise Refused("The request isn't JSON.") from None
        if not isinstance(message, dict):
            raise Refused("The request isn't a JSON object.")
        return message

    def save(self, size: int, file: IO[bytes]) -> None:
        """Write the file that follows. Anything after its size is never read."""
        start, self._extra = self._extra[:size], b""
        file.write(start)
        left = size - len(start)
        while left:
            piece = self._piece(min(left, PIECE))
            file.write(piece)
            left -= len(piece)
        file.flush()

    def _piece(self, most: int) -> bytes:
        piece = b""
        left = self._deadline - time.monotonic()
        if left > 0:
            self._connection.settimeout(min(READ_SECONDS, left))
            with suppress(TimeoutError):
                piece = self._connection.recv(most)
        if not piece:
            raise Refused("The request didn't arrive completely. Try again.")
        return piece


def _field[T](message: dict[str, object], name: str, kind: type[T]) -> T:
    value = message.get(name)
    # Python counts True as a number
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise Refused(f"The request has no usable {name}.")
    return value


def _size(message: dict[str, object], most: int) -> int:
    size = _field(message, "size", int)
    if size < 0:
        raise Refused("The request has no usable size.")
    if size > most:
        raise Refused(f"That is too big: at most {most // MEGABYTE} MB can be sent.")
    return size


@dataclass(frozen=True)
class Service:
    """Does what one request asks, for one repository."""

    full_name: str  # owner/name
    data: Path  # Only for this service. The agent can't reach it
    client: httpx.Client
    git_url: str

    @property
    def copy(self) -> Path:
        """What GitRepository keeps of GitHub, and can fetch again."""
        return self.data / "repository"

    def answer(self, connection: socket.socket) -> dict[str, str]:
        try:
            return {"ok": self._do(Incoming(connection))}
        except Refused as refused:
            return {"error": str(refused)}
        except TokenError as error:  # Before anything was published
            logger.error("No token to publish with. %s", error)
        except Exception as error:  # noqa: BLE001
            # Only the type, because the text could hold a secret
            logger.error("A request failed: %s", type(error).__name__)
        return {"error": FAILED}

    def _do(self, incoming: Incoming) -> str:
        message = incoming.message()
        match message.get("do"):
            case "publish":
                return self._publish(message, incoming)
            case "media":
                return self._add_media(message, incoming)
        raise Refused("The request must ask to publish or to add media.")

    def _publish(self, message: dict[str, object], incoming: Incoming) -> str:
        request = PublishRequest(
            branch=_field(message, "branch", str),
            title=_field(message, "title", str),
            body=_field(message, "body", str),
            requested_by=_field(message, "requested_by", str),
            is_ready=_field(message, "is_ready", bool),
        )
        check_publish(request)  # Before reading a file it would refuse anyway
        size = _size(message, MAX_BUNDLE)
        if not size:
            return self._publisher().publish(request, None)
        discard_if_large(self.copy)  # Before the bundle, which needs room too
        with tempfile.NamedTemporaryFile(dir=self.data, prefix=BUNDLE_PREFIX) as bundle:
            incoming.save(size, bundle)
            return self._publisher().publish(request, bundle.name)

    def _add_media(self, message: dict[str, object], incoming: Incoming) -> str:
        request = MediaRequest(
            branch=_field(message, "branch", str), name=_field(message, "name", str)
        )
        check_media(request)
        size = _size(message, MAX_IMAGE)
        if not size:
            raise Refused(f"{request.name} is empty.")
        image = io.BytesIO()
        incoming.save(size, image)
        return self._publisher().add_media(request, image.getvalue())

    def _publisher(self) -> Publisher:
        """With a token of its own, which goes when the request is done."""
        token = write_token_for(self.client)
        git = GitRepository(self.copy, self.git_url, lambda: token)
        github = GitHub(self.client, self.full_name, lambda: token)
        return Publisher(git, github, github, self.full_name)


class _Handler(socketserver.BaseRequestHandler):
    server: "Server"

    def handle(self) -> None:
        answer = self.server.service.answer(self.request)
        self.request.settimeout(READ_SECONDS)
        self.request.sendall(json.dumps(answer).encode() + b"\n")


class Server(socketserver.UnixStreamServer):
    """Takes one request at a time, which GitRepository relies on."""

    def __init__(self, path: Path, service: Service) -> None:
        self.service = service
        service.data.mkdir(parents=True, exist_ok=True)
        for left_behind in service.data.glob(f"{BUNDLE_PREFIX}*"):
            left_behind.unlink()
        discard(service.copy)  # It may be half written, or full
        path.unlink(missing_ok=True)
        # From the start, and not by changing whatever has that name afterwards
        previous = os.umask(SOCKET_UMASK)
        try:
            super().__init__(str(path), _Handler)
        finally:
            os.umask(previous)

    def handle_error(self, request: object, client_address: object) -> None:
        """Such as a client that left before its answer."""
        logger.warning("Couldn't answer: %s", type(sys.exception()).__name__)


def _keep_refreshing(client: httpx.Client) -> None:
    while True:
        try:
            seconds = refresh_read_token(client)
        except Exception as error:  # noqa: BLE001
            # Or the thread would end, and the agent's token an hour later
            logger.error("Kept the previous token. %s", type(error).__name__)
            seconds = RETRY_SECONDS
        time.sleep(seconds)


def _stop(*_: object) -> None:
    """Python ignores the signal to stop when it is a container's first process."""
    sys.exit(0)


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    signal.signal(signal.SIGTERM, _stop)
    path = Path(os.environ.get("OPEN_PR_SOCKET", "/run/open-pr/socket"))
    data = Path(os.environ.get("OPEN_PR_DATA", "/data"))
    # Or it would delete a "repository" folder wherever it was started
    if not data.is_absolute():
        logger.error("Couldn't start: OPEN_PR_DATA must be a full path, such as /data")
        return 1
    with httpx.Client(timeout=GITHUB_SECONDS, follow_redirects=False) as client:
        try:
            full_name = repository()
            git_url = f"https://github.com/{full_name}.git"
            server = Server(path, Service(full_name, data, client, git_url))
        except (TokenError, OSError) as error:
            logger.error("Couldn't start: %s", error)
            return 1
        with server:
            threading.Thread(
                target=_keep_refreshing, args=(client,), daemon=True
            ).start()
            server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
