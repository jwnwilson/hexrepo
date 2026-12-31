#!/bin/bash
# Lists the secrets that a rebuild needs and can't find. Never shows a value.
set -euo pipefail

cd "$(dirname "$0")/.."
missing=0
absent() { missing=$((missing + 1)); echo "Missing: $1"; }

on_github=$(gh secret list --json name --jq '.[].name'; gh secret list --env production --json name --jq '.[].name')
needed=$(grep -ohE 'secrets\.[A-Z][A-Z0-9_]+' ../../.github/workflows/*.yaml | cut -d . -f 2 | sort -u)
for name in $needed; do
  [[ $name == GITHUB_TOKEN ]] || grep -qx "$name" <<< "$on_github" || absent "$name, in GitHub's production environment"
done

settings() { # project, its file, its options...
  (cd ../openhands && PYTHONPATH=src uv run --frozen python -m harness.settings "../$1" --env-file "$2" "${@:3}" 2>&1) ||
    absent "something in projects/$1, named above"
}
settings openhands .env.k3s
settings pi_roam .env.roam --service roam
ENV_FILE=../raspberry_kube/.env.edge ../openhands/scripts/setting.sh DIGITALOCEAN_TOKEN > /dev/null 2>&1 ||
  absent "DIGITALOCEAN_TOKEN. Copy it, then run make secret NAME=DIGITALOCEAN_TOKEN"

((missing == 0)) || exit 1
echo "Every secret is there."
