#!/bin/bash
# Saves the settings of the previews' login on the cluster, and nothing else. Safe
# to run before the sandboxes are deployed. `make deploy` runs it too.
set -euo pipefail

NODE=desktop-worker-01
NAMESPACE=pi-roam

cd "$(dirname "$0")/.."
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT

./scripts/render.sh > "$staging/app.yaml"
callbacks=$(grep -oE 'https://sandbox-pi-[0-9]+\.[a-z.]+/oauth2/callback' "$staging/app.yaml")
export PYTHONPATH=../openhands/src
uv run --frozen python -m harness.settings . "$staging/secrets" \
  --env-file .env.roam --service roam
# With a cookie secret of its own, so a preview's cookie never opens Pi Roam
uv run --frozen python -m harness.sandbox_login "$staging/secrets/edge.env" "$staging/preview.env"

if ! kubectl get node "$NODE" > /dev/null; then
  echo "kubectl isn't connected to the cluster that has $NODE." >&2
  exit 1
fi
kubectl create secret generic preview-login -n "$NAMESPACE" \
  --from-env-file="$staging/preview.env" --dry-run=client -o yaml | kubectl apply -f -

echo "Saved the previews' login. In Auth0, allow these callback URLs too:"
echo "$callbacks"
