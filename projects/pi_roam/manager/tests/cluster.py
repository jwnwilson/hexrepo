"""A stand-in for the Kubernetes API, over real HTTP. It knows only what the service
may do, and answers 403 to everything else, as the cluster does."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

SPACE = "/api/v1/namespaces/pi-roam"
SETTINGS = f"{SPACE}/configmaps/sandbox-settings"
SANDBOX = "/apis/apps/v1/namespaces/pi-roam/statefulsets/sandbox"
PODS = f"{SPACE}/pods"
METRICS = "/apis/metrics.k8s.io/v1beta1/namespaces/pi-roam/pods"
TOKEN = "made-up"


def limits(memory: str, cpu: str) -> list[dict[str, Any]]:
    return [
        {"name": "sandbox", "resources": {"limits": {"cpu": cpu, "memory": memory}}},
        {"name": "docker", "resources": {"limits": {"cpu": "4", "memory": "1536Mi"}}},
    ]


def pod(memory: str = "4Gi", cpu: str = "4", ready: str = "True") -> dict[str, Any]:
    return {
        "metadata": {},
        "spec": {"containers": limits(memory, cpu)},
        "status": {"conditions": [{"type": "Ready", "status": ready}]},
    }


class FakeCluster:
    def __init__(self) -> None:
        self.objects: dict[str, Any] = {
            SETTINGS: {"data": {"number": "2", "memoryGb": "4", "cpus": "4"}},
            SANDBOX: {
                "spec": {
                    "replicas": 2,
                    "template": {"spec": {"containers": limits("4Gi", "4")}},
                }
            },
            f"{PODS}/sandbox-0": pod(),
            f"{PODS}/sandbox-1": pod(),
        }
        self.changes: list[tuple[str, str, Any]] = []
        # A path, and the status to answer there
        self.refuses: dict[tuple[str, str], int] = {}
        cluster = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size)) if size else None
                allowed = self.headers["Authorization"] == f"Bearer {TOKEN}"
                status, found = (
                    cluster.handle(self.command, self.path, body)
                    if allowed
                    else (401, {})
                )
                content = json.dumps(found).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            do_GET = do_PATCH = do_DELETE = answer

            def log_message(self, format: str, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(
            target=self.server.serve_forever, args=(0.01,), daemon=True
        ).start()

    def handle(self, verb: str, path: str, body: Any) -> tuple[int, Any]:
        if (refused := self.refuses.get((verb, path))) is not None:
            return refused, {"message": "private words"}
        is_pod = path.startswith((f"{PODS}/sandbox-", f"{METRICS}/sandbox-"))
        if path not in {SETTINGS, SANDBOX} and not is_pod:
            return 403, {}
        if path not in self.objects:
            return 404, {}
        if verb == "GET":
            return 200, self.objects[path]
        self.changes.append((verb, path, body))
        if path == SETTINGS:
            self.objects[path] = {"data": body["data"]}
        elif path == SANDBOX:
            wanted = body["spec"]
            self.objects[path] = {
                "spec": {"replicas": wanted["replicas"], "template": wanted["template"]}
            }
        return 200, {}

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
