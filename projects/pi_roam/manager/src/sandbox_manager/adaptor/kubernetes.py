"""The Kubernetes API, with only the calls that the service's role allows."""

import json
import re
import ssl
import urllib.error
import urllib.request
from collections.abc import Mapping
from http.client import HTTPException
from pathlib import Path
from typing import Any

from sandbox_manager.domain.models import Pod, Unavailable

CONTAINER = "sandbox"
DOCKER = "docker"
GRACE_SECONDS = 10  # Pi Roam tries the new one after 20
BYTES = {"": 1, "Ki": 2**10, "Mi": 2**20, "Gi": 2**30}


class Kubernetes:
    def __init__(
        self,
        url: str,
        namespace: str,
        token: Path,
        *,
        certificate: Path | None = None,
        timeout: float = 10,
    ) -> None:
        self._url = url
        self._token = token
        self._timeout = timeout
        self._tls = ssl.create_default_context(cafile=certificate)
        space = f"namespaces/{namespace}"
        self._pods = f"/api/v1/{space}/pods"
        self._used = f"/apis/metrics.k8s.io/v1beta1/{space}/pods"
        self._settings = f"/api/v1/{space}/configmaps/sandbox-settings"
        self._set = f"/apis/apps/v1/{space}/statefulsets/sandbox"

    def read_settings(self) -> Mapping[str, str]:
        found = self._ask("GET", self._settings) or {}
        return found.get("data") or {}

    def save_settings(self, values: Mapping[str, str]) -> None:
        self._change(self._settings, {"data": dict(values)})

    def read_size(self) -> tuple[int, str, str]:
        found = self._ask("GET", self._set)
        if found is None:
            raise Unavailable("The sandboxes aren't installed.")
        spec = found["spec"]
        return spec["replicas"], *_limits(spec["template"]["spec"])

    def change_size(self, number: int, memory: str, cpu: str) -> None:
        # Kubernetes finds the container by its name, and leaves the others
        container = {
            "name": CONTAINER,
            "resources": {"limits": {"memory": memory, "cpu": cpu}},
        }
        template = {"spec": {"containers": [container]}}
        self._change(self._set, {"spec": {"replicas": number, "template": template}})

    def read_pod(self, name: str) -> Pod | None:
        pod = self._ask("GET", f"{self._pods}/{name}")
        if pod is None:
            return None
        conditions = pod.get("status", {}).get("conditions", [])
        is_ready = {"Ready": "True"}.items() <= {
            (one["type"], one["status"]) for one in conditions
        }
        is_stopping = "deletionTimestamp" in pod["metadata"]
        used = self._memory_used(name)
        return Pod(
            is_ready and not is_stopping,
            *_limits(pod["spec"]),
            memory_used_mb=used.get(CONTAINER),
            docker_memory_used_mb=used.get(DOCKER),
        )

    def delete_pod(self, name: str) -> None:
        # If it is gone already, its replacement is on its way
        self._ask(
            "DELETE", f"{self._pods}/{name}", {"gracePeriodSeconds": GRACE_SECONDS}
        )

    def _memory_used(self, name: str) -> dict[str, int]:
        """In megabytes, by container. Nothing if it can't be measured now."""
        try:
            found = self._ask("GET", f"{self._used}/{name}") or {}
        except Unavailable:
            return {}
        return {
            one["name"]: _megabytes(one["usage"]["memory"])
            for one in found.get("containers", [])
        }

    def _change(self, path: str, body: dict[str, Any]) -> None:
        if self._ask("PATCH", path, body) is None:
            raise Unavailable("The sandboxes aren't installed.")

    def _ask(
        self, verb: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """None if there is no such thing."""
        kind = "strategic-merge-patch+json" if verb == "PATCH" else "json"
        request = urllib.request.Request(
            self._url + path,
            method=verb,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                # Read each time, because Kubernetes renews it
                "Authorization": f"Bearer {self._token.read_text().strip()}",
                "Content-Type": f"application/{kind}",
            },
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self._timeout, context=self._tls
            ) as answer:
                found: dict[str, Any] = json.load(answer)
                return found
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise Unavailable(
                f"The cluster refused, with error {error.code}."
            ) from None
        except (OSError, HTTPException, ValueError):
            raise Unavailable("The cluster didn't answer.") from None


def _limits(pod: dict[str, Any]) -> tuple[str, str]:
    (limits,) = [
        one["resources"]["limits"]
        for one in pod["containers"]
        if one["name"] == CONTAINER
    ]
    return limits["memory"], limits["cpu"]


def _megabytes(quantity: str) -> int:
    match = re.fullmatch(r"(\d+)(Ki|Mi|Gi|)", quantity)
    if match is None:
        raise Unavailable("The cluster measured memory in a unit that isn't known.")
    return round(int(match[1]) * BYTES[match[2]] / 2**20)
