"""A small HTTP service, which only Pi Roam's pod can reach.

    GET  /sandboxes                   the settings, and what runs
    PUT  /settings                    {"number": 2, "memoryGb": 4, "cpus": 4}
    POST /sandboxes/<name>/restart

Errors are {"error": "<text>"}. Agents in Pi Roam's pod can call it too, so it does
nothing that loses files, and everything has limits.
"""

import json
import logging
import os
import re
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from sandbox_manager.adaptor.kubernetes import Kubernetes
from sandbox_manager.domain.manager import Manager
from sandbox_manager.domain.models import Refused, Sandbox, Unavailable
from sandbox_manager.domain.rules import as_shown, check_settings

PORT = 8012
APPLY_EVERY_SECONDS = 60
READ_SECONDS = 5
MAX_BODY = 1024
RESTART = re.compile(r"/sandboxes/([^/]+)/restart")
LOGIN = Path("/var/run/secrets/kubernetes.io/serviceaccount")

logger = logging.getLogger(__name__)


def server(
    address: tuple[str, int], manager: Manager, *, node_gb: float, other_gb: float
) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        timeout = READ_SECONDS

        def do_GET(self) -> None:
            self._answer({"/sandboxes": self._look, "/health": dict}.get(self.path))

        def do_PUT(self) -> None:
            self._answer(self._configure if self.path == "/settings" else None)

        def do_POST(self) -> None:
            match = RESTART.fullmatch(self.path)
            self._answer(match and (lambda: self._restart(match[1])))

        def _look(self) -> dict[str, Any]:
            settings, sandboxes = manager.look()
            return {
                "settings": as_shown(settings),
                "nodeMemoryGb": node_gb,
                "otherMemoryGb": other_gb,
                "sandboxes": [_shown(one) for one in sandboxes],
            }

        def _configure(self) -> dict[str, Any]:
            settings = check_settings(self._body())
            manager.configure(settings)
            logger.info("Changed to %s", settings)
            return {"settings": as_shown(settings)}

        def _restart(self, name: str) -> dict[str, Any]:
            manager.restart(name)
            logger.info("Restarted %s", name)
            return {"restarted": name}

        def _body(self) -> object:
            size = self.headers.get("Content-Length", "")
            if not re.fullmatch(r"\d{1,4}", size) or int(size) > MAX_BODY:
                raise Refused("Send a short JSON object.")
            try:
                return json.loads(self.rfile.read(int(size)))
            except ValueError:
                raise Refused("The request isn't JSON.") from None

        def _answer(self, action: Any) -> None:
            if action is None:
                self._send(404, {"error": "There is nothing here."})
                return
            try:
                self._send(200, action())
            except Refused as error:
                self._send(400, {"error": str(error)})
            except Unavailable as error:
                logger.warning("%s %s: %s", self.command, self.path, error)
                self._send(502, {"error": str(error)})
            except Exception:
                logger.exception("%s %s failed", self.command, self.path)
                self._send(500, {"error": "This failed. Its log says why."})

        def _send(self, status: int, answer: dict[str, Any]) -> None:
            content = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format: str, *args: object) -> None:
            """Not every look, or they would hide the changes."""

    return ThreadingHTTPServer(address, Handler)


def _shown(sandbox: Sandbox) -> dict[str, Any]:
    return {
        "name": sandbox.name,
        "isReady": sandbox.is_ready,
        "isUpToDate": sandbox.is_up_to_date,
        "memoryGb": sandbox.memory_gb,
        "memoryUsedMb": sandbox.memory_used_mb,
        "dockerMemoryUsedMb": sandbox.docker_memory_used_mb,
    }


def keep_applying(manager: Manager, stop: threading.Event, pause: float) -> None:
    """Finishes a change that stopped halfway, and undoes one that a deploy made."""
    while not stop.wait(pause):
        try:
            manager.apply()
        except Unavailable as error:
            logger.warning("Could not apply the settings: %s", error)
        except Exception:
            logger.exception("Could not apply the settings")


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    host, port = (
        os.environ["KUBERNETES_SERVICE_HOST"],
        os.environ["KUBERNETES_SERVICE_PORT"],
    )
    cluster = Kubernetes(
        f"https://{host}:{port}",
        "pi-roam",
        LOGIN / "token",
        certificate=LOGIN / "ca.crt",
    )
    manager = Manager(cluster)
    running = server(
        ("0.0.0.0", PORT),
        manager,
        node_gb=float(os.environ["NODE_MEMORY_GB"]),
        other_gb=float(os.environ["OTHER_MEMORY_GB"]),
    )
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    passes = (manager, threading.Event(), APPLY_EVERY_SECONDS)
    threading.Thread(target=keep_applying, args=passes, daemon=True).start()
    running.serve_forever()


if __name__ == "__main__":
    main()
