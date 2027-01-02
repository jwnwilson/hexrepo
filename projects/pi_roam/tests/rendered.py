"""Finds things in the manifests that scripts/render.sh prints."""

import os
import subprocess
from pathlib import Path
from typing import Any

import yaml

RENDER = Path(__file__).resolve().parents[1] / "scripts/render.sh"
PRIVATE_NETWORKS = {
    "10.0.0.0/8",
    "100.64.0.0/10",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.168.0.0/16",
}
# scripts/deploy.sh puts the nodes' public addresses there, if they have any
BLOCKED = PRIVATE_NETWORKS | {"BLOCKED_ADDRESSES"}
Manifest = dict[str, Any]


def render(*number: str, target: str = "home") -> list[Manifest]:
    rendered = subprocess.run(
        [RENDER, *number],
        env={**os.environ, "TARGET": target},
        capture_output=True,
        text=True,
        check=True,
    )
    return list(yaml.safe_load_all(rendered.stdout))


def find(manifests: list[Manifest], kind: str, name: str) -> Manifest:
    return next(
        m for m in manifests if m["kind"] == kind and m["metadata"]["name"] == name
    )


def pod_specs(manifests: list[Manifest]) -> list[Manifest]:
    return [
        m["spec"]["template"]["spec"]
        for m in manifests
        if m["kind"] in {"StatefulSet", "Deployment"}
    ]


def containers(pod: Manifest) -> list[Manifest]:
    return [*pod.get("initContainers", []), *pod["containers"]]


def container(pod: Manifest, name: str) -> Manifest:
    return next(c for c in containers(pod) if c["name"] == name)


def mounts(item: Manifest) -> dict[str, tuple[str, str | None]]:
    return {
        m["mountPath"]: (m["name"], m.get("subPath"))
        for m in item.get("volumeMounts", [])
    }


def env_secrets(item: Manifest) -> set[str]:
    sources = (variable.get("valueFrom", {}) for variable in item.get("env", []))
    return {s["secretKeyRef"]["name"] for s in sources if "secretKeyRef" in s}


def readers(pod: Manifest, secret: str) -> set[str]:
    volumes = {
        v["name"]
        for v in pod["volumes"]
        if v.get("secret", {}).get("secretName") == secret
    }
    return {
        c["name"]
        for c in containers(pod)
        if volumes & {name for name, _ in mounts(c).values()}
        or any(s["secretRef"]["name"] == secret for s in c.get("envFrom", []))
        or secret in env_secrets(c)
    }
