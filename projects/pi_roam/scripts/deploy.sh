#!/bin/bash
# Checks the settings, then installs or updates Pi Roam on the K3s cluster.
set -euo pipefail
shopt -s extglob

NODE=desktop-worker-01
NAMESPACE=pi-roam
ROLLOUT_TIMEOUT=10m # The first download is over 1 GB

cd "$(dirname "$0")/.."
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT
secrets=$staging/secrets

PYTHONPATH=../openhands/src uv run --frozen python -m harness.settings . "$secrets" \
  --env-file .env.roam --service roam
# Pods only read most secrets when they start, so a change to one restarts them.
# The Notion settings are read before every pass, so they don't need that.
version=$(cat "$secrets"/!(notion.env) | shasum -a 256 | cut -d ' ' -f 1)
kubectl kustomize --load-restrictor LoadRestrictionsNone infra/app |
  sed "s/SET_BY_DEPLOY/$version/" > "$staging/app.yaml"

if unpinned=$(grep -E '^ +(- )?image: ' "$staging/app.yaml" | grep -v '@sha256:'); then
  echo "Add the digest to infra/app/kustomization.yaml for:$unpinned" >&2
  exit 1
fi
ui_host=$(sed -n 's/^UI_HOST=//p' "$secrets/edge.env")
if ! grep -qxF "  - host: $ui_host" "$staging/app.yaml"; then
  echo "UI_HOST in .env.roam doesn't match infra/app/ingress.yaml." >&2
  exit 1
fi
if ! kubectl get node "$NODE" > /dev/null; then
  echo "kubectl isn't connected to the cluster that has $NODE." >&2
  exit 1
fi

../openhands/scripts/check-agent-permissions.sh "$NAMESPACE"
kubernetes_api=$(../openhands/scripts/kubernetes-api-address.sh)

save_secret() { # name, source...
  kubectl create secret generic "$1" -n "$NAMESPACE" "${@:2}" --dry-run=client -o yaml |
    kubectl apply -f -
}

kubectl apply -f infra/app/namespace.yaml
save_secret roam --from-env-file="$secrets/roam.env"
save_secret login --from-env-file="$secrets/edge.env"
save_secret login-emails --from-file="$secrets/allowed-emails.txt"
save_secret github-app --from-env-file="$secrets/github.env"
save_secret github-app-key --from-file="$secrets/github-app.pem"
if [[ -f "$secrets/notion.env" ]]; then
  save_secret roam-notion --from-env-file="$secrets/notion.env"
else
  kubectl delete secret roam-notion -n "$NAMESPACE" --ignore-not-found
fi
sed "s/KUBERNETES_API/$kubernetes_api/" "$staging/app.yaml" | kubectl apply -f -

kubectl rollout status -n "$NAMESPACE" deployment/login --timeout="$ROLLOUT_TIMEOUT"
kubectl rollout status -n "$NAMESPACE" statefulset/roam --timeout="$ROLLOUT_TIMEOUT"
echo "Deployed. Run 'make verify', then sign in at https://$ui_host"
