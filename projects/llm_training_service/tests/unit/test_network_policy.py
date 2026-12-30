"""Both ingress controllers must reach llm-api, or it stops answering when the
cluster's tunnel switches between them."""
from __future__ import annotations

from pathlib import Path

import yaml

POLICY_YAML = Path(__file__).resolve().parents[2] / "infra" / "k3s" / "app" / "llm-api" / "network-policy.yaml"


def test_llm_api_accepts_only_the_ingress_controllers_and_the_worker():
    policy = yaml.safe_load(POLICY_YAML.read_text())

    peers = [peer for rule in policy["spec"]["ingress"] for peer in rule["from"]]

    assert peers == [
        {"podSelector": {"matchLabels": {"app.kubernetes.io/name": "ingress-nginx"}}},
        {
            "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "traefik"}},
            "podSelector": {"matchLabels": {"app.kubernetes.io/name": "traefik"}},
        },
        {"podSelector": {"matchLabels": {"app": "temporal-worker"}}},
    ]
