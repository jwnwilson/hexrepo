#!/bin/bash
# Checks the settings, then installs or updates Pi Roam on the K3s cluster.
# With --keep-secrets it needs no settings, and leaves the ones on the cluster as
# they are. GitHub deploys that way.
# It keeps the image that is running, unless IMAGE_DIGEST names another.
set -euo pipefail
shopt -s extglob

NODE=desktop-worker-01
NAMESPACE=pi-roam
ROLLOUT_TIMEOUT=10m # The first download is over 1 GB

case "${1:-}" in
  "") keeps_secrets=false ;;
  --keep-secrets) keeps_secrets=true ;;
  *) echo "Usage: deploy.sh [--keep-secrets]" >&2; exit 1 ;;
esac

cd "$(dirname "$0")/.."
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT
secrets=$staging/secrets

ui_host=$(sed -n 's/^    - host: //p' infra/app/ingress.yaml)

if ! "$keeps_secrets"; then
  PYTHONPATH=../openhands/src uv run --frozen python -m harness.settings . "$secrets" \
    --env-file .env.roam --service roam
  if ! grep -qxF "UI_HOST=$ui_host" "$secrets/edge.env"; then
    echo "UI_HOST in .env.roam doesn't match infra/app/ingress.yaml." >&2
    exit 1
  fi
fi
if ! kubectl get node "$NODE" > /dev/null; then
  echo "kubectl isn't connected to the cluster that has $NODE." >&2
  exit 1
fi

running() { # Prints one value of what is installed, or nothing
  kubectl get statefulset roam -n "$NAMESPACE" --ignore-not-found -o jsonpath="{.spec.template.$1}"
}
# Pods only read most secrets when they start, so a change to one restarts them.
# The Notion settings are read before every pass, so they don't need that.
if "$keeps_secrets"; then
  version=$(running 'metadata.annotations.pi-roam/secrets')
else
  version=$(cat "$secrets"/!(notion.env) | shasum -a 256 | cut -d ' ' -f 1)
fi
if [[ ! "$version" =~ ^[0-9a-f]{64}$ ]]; then
  echo "Pi Roam isn't installed yet. Run 'make deploy' first." >&2
  exit 1
fi
# A full deploy saves it itself
if "$keeps_secrets"; then
  preview_login=$(kubectl get secret preview-login -n "$NAMESPACE" --ignore-not-found -o name)
  if [[ -z "$preview_login" ]]; then
    echo "The previews' login has no settings. Run 'make sandbox-setup' first." >&2
    exit 1
  fi
fi
# GitHub gives the image that it has just built. Set but empty is a mistake
image=$(running 'spec.containers[?(@.name=="roam")].image')
digest=${IMAGE_DIGEST-${image##*@}}
if [[ ! "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]; then
  echo "Which image? Set IMAGE_DIGEST to the digest that the Pi Roam workflow published." >&2
  exit 1
fi
./scripts/render.sh |
  sed "s/SET_BY_DEPLOY/$version/; s/IMAGE_DIGEST/$digest/" > "$staging/app.yaml"

../openhands/scripts/check-agent-permissions.sh "$NAMESPACE"
kubernetes_api=$(../openhands/scripts/kubernetes-api-address.sh)
# Any preview that the number doesn't ask for, also after a deploy that stopped halfway
previews=$(seq -s , "$(< infra/app/sandbox-count)")
previews=${previews%,} # macOS ends with one
leftover=$(kubectl get deployment,service,ingress,networkpolicy -n "$NAMESPACE" \
  -l "pi-roam/preview,pi-roam/preview notin ($previews)" --ignore-not-found -o name)
./scripts/check-sandboxes.sh "$staging/app.yaml"

save_secret() { # name, source...
  kubectl create secret generic "$1" -n "$NAMESPACE" "${@:2}" --dry-run=client -o yaml |
    kubectl apply -f -
}
save_secrets() {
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
  ./scripts/sandbox-setup.sh
}

kubectl apply -f infra/app/namespace.yaml
if ! "$keeps_secrets"; then save_secrets; fi
sed "s/KUBERNETES_API/$kubernetes_api/" "$staging/app.yaml" | kubectl apply -f -
# Their certificates stay, and so do the files of a removed sandbox
if [[ -n "$leftover" ]]; then
  # shellcheck disable=SC2086 # One argument for each name
  kubectl delete -n "$NAMESPACE" --ignore-not-found $leftover
fi

kubectl rollout status -n "$NAMESPACE" deployment/login --timeout="$ROLLOUT_TIMEOUT"
kubectl rollout status -n "$NAMESPACE" deployment/hooks --timeout="$ROLLOUT_TIMEOUT"
kubectl rollout status -n "$NAMESPACE" statefulset/roam --timeout="$ROLLOUT_TIMEOUT"
kubectl rollout status -n "$NAMESPACE" statefulset/sandbox --timeout="$ROLLOUT_TIMEOUT"
kubectl rollout status -n "$NAMESPACE" deployment/whisper --timeout="$ROLLOUT_TIMEOUT"
for number in ${previews//,/ }; do
  kubectl rollout status -n "$NAMESPACE" "deployment/preview-$number" --timeout="$ROLLOUT_TIMEOUT"
done
echo "Deployed. Run 'make verify', then sign in at https://$ui_host"
