#!/bin/bash
# Checks the settings, then installs or updates OpenHands on the K3s cluster.
# With --keep-secrets it needs no settings, and leaves the ones on the cluster as
# they are. GitHub deploys that way. With --only-download as well, it stops after it has
# downloaded the images. GitHub waits for working agents after that, not before.
set -euo pipefail

NODE=desktop-worker-01
NAMESPACE=openhands
ROLLOUT_TIMEOUT=10m
APPS_IN_POD=/tmp/harness-apps

only_downloads=false
case "$*" in
  "") keeps_secrets=false ;;
  --keep-secrets) keeps_secrets=true ;;
  "--keep-secrets --only-download") keeps_secrets=true only_downloads=true ;;
  *) echo "Usage: k3s-deploy.sh [--keep-secrets [--only-download]]" >&2; exit 1 ;;
esac

cd "$(dirname "$0")/.."
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT
secrets=$staging/secrets

kubectl kustomize --load-restrictor LoadRestrictionsNone infra/k3s/app > "$staging/app.yaml"
ui_host=$(sed -n 's/^    - host: //p' infra/k3s/app/ingress.yaml)

if ! "$keeps_secrets"; then
  PYTHONPATH=src uv run --frozen python -m harness.settings . "$secrets" --env-file .env.k3s
  if ! grep -qxF "UI_HOST=$ui_host" "$secrets/edge.env"; then
    echo "UI_HOST in .env.k3s doesn't match infra/k3s/app/ingress.yaml." >&2
    exit 1
  fi
fi
if ! kubectl get node "$NODE" > /dev/null; then
  echo "kubectl isn't connected to the cluster that has $NODE." >&2
  exit 1
fi
if "$keeps_secrets" && ! kubectl get secret -n "$NAMESPACE" -o name \
  canvas login sandbox-login login-emails github-app github-app-key > /dev/null; then
  echo "The cluster doesn't have all the secrets yet. Run 'make k3s-deploy' first." >&2
  exit 1
fi

# The login and OpenHands refuse any address but the one in their secrets
if "$keeps_secrets"; then
  saved_host=$(kubectl get secret login -n "$NAMESPACE" -o jsonpath='{.data.UI_HOST}' | base64 -d)
  if [[ "$saved_host" != "$ui_host" ]]; then
    echo "The cluster's secrets are for another address than $ui_host. Run 'make k3s-deploy' first." >&2
    exit 1
  fi
fi

./scripts/check-agent-permissions.sh "$NAMESPACE"
kubernetes_api=$(./scripts/kubernetes-api-address.sh)
apply() { # label selector
  sed "s/KUBERNETES_API/$kubernetes_api/; s/SECRET_VERSIONS/${secret_versions:-}/" "$staging/app.yaml" |
    kubectl apply -l "$1" -f -
}

save_secret() { # name, source...
  kubectl create secret generic "$1" -n "$NAMESPACE" "${@:2}" --dry-run=client -o yaml |
    kubectl apply -f -
}
save_secrets() {
  PYTHONPATH=src uv run --frozen python -m harness.sandbox_login "$secrets/edge.env" "$secrets/sandbox.env"
  # Joined with &&, because bash ignores "set -e" inside $(...)
  saved=$(
    save_secret canvas --from-env-file="$secrets/canvas.env" &&
      save_secret login --from-env-file="$secrets/edge.env" &&
      save_secret sandbox-login --from-env-file="$secrets/sandbox.env" &&
      save_secret login-emails --from-file="$secrets/allowed-emails.txt" &&
      save_secret github-app --from-env-file="$secrets/github.env" &&
      save_secret github-app-key --from-file="$secrets/github-app.pem"
  )
  # Needs no restart: the harness helper and the task board read it each time
  if [[ -f "$secrets/notion.env" ]]; then
    save_secret notion --from-env-file="$secrets/notion.env"
  else
    kubectl delete secret notion -n "$NAMESPACE" --ignore-not-found
  fi
  # The same goes for the App that records approvals
  if [[ -f "$secrets/approver.env" ]]; then
    save_secret approver --from-env-file="$secrets/approver.env"
    save_secret approver-key --from-file="$secrets/approver-app.pem"
  else
    kubectl delete secret approver approver-key -n "$NAMESPACE" --ignore-not-found
  fi
}

# Not mounted, because a change to a page would then restart OpenHands. That keeps a copy
# of its own on its volume, which survives a restart
install_apps() {
  # The setting stops macOS from adding files of its own
  COPYFILE_DISABLE=1 tar -C apps -cf - chat-extras/{canvas-extension.json,extension.js} \
    task-board/{canvas-extension.json,extension.js,icon.svg} |
    kubectl exec -i -n "$NAMESPACE" canvas-0 -c canvas -- \
      sh -c "rm -rf $APPS_IN_POD && mkdir $APPS_IN_POD && tar -xf - -C $APPS_IN_POD" &&
    kubectl exec -n "$NAMESPACE" canvas-0 -c canvas -- \
      env PYTHONPATH=/opt/harness/src "APPS_DIR=$APPS_IN_POD" \
      python3 -m harness.canvas_app chat-extras task-board
}

pod_id() { kubectl get pod canvas-0 -n "$NAMESPACE" --ignore-not-found -o jsonpath='{.metadata.uid}'; }

kubectl apply -f infra/k3s/app/namespace.yaml
./scripts/pull-images.sh "$NAMESPACE" "$staging/app.yaml" "$NODE"
if "$only_downloads"; then exit 0; fi
old_pod=$(pod_id)
saved=""
if ! "$keeps_secrets"; then save_secrets; fi
SECONDS=0
apply "app!=harness-helper"

# Pods only read these secrets when they start
if [[ "$saved" == *configured* ]]; then
  echo "A secret changed, so OpenHands is restarting."
  kubectl rollout restart -n "$NAMESPACE" statefulset/canvas deployment/login deployment/sandbox-login
fi
kubectl rollout status -n "$NAMESPACE" deployment/login --timeout="$ROLLOUT_TIMEOUT"
kubectl rollout status -n "$NAMESPACE" deployment/sandbox-login --timeout="$ROLLOUT_TIMEOUT"
kubectl rollout status -n "$NAMESPACE" statefulset/canvas --timeout="$ROLLOUT_TIMEOUT"
[[ -z "$old_pod" || "$(pod_id)" == "$old_pod" ]] || echo "OpenHands restarted, and was away for up to $SECONDS seconds."
# Only now, because an older version has the helper in OpenHands' pod, and two of them
# could start the same task. It restarts if a secret changed since its pod was made, also if
# that was in a deploy that failed
secret_versions=$(kubectl get secret canvas github-app github-app-key -n "$NAMESPACE" \
  -o jsonpath='{.items[*].metadata.resourceVersion}')
if [[ ! "$secret_versions" =~ ^[0-9]+\ [0-9]+\ [0-9]+$ ]]; then
  echo "Kubernetes didn't give the versions of the harness helper's secrets." >&2
  exit 1
fi
apply "app=harness-helper"

failed=false
if ! install_apps; then
  echo "The chat extras or the task board page were not installed. Run the deploy again to retry." >&2
  failed=true
fi
kubectl exec -n "$NAMESPACE" canvas-0 -c canvas -- \
  env PYTHONPATH=/opt/harness/src python3 -m harness.weekly_review --day thursday ||
  echo "The weekly skills review was not scheduled. Run the deploy again to retry." >&2
# OpenHands works without it, and has already downloaded its image
kubectl rollout status -n "$NAMESPACE" deployment/board --timeout=2m ||
  echo "The task board did not start. Run 'make k3s-status'." >&2
if ! kubectl rollout status -n "$NAMESPACE" deployment/harness-helper --timeout="$ROLLOUT_TIMEOUT"; then
  echo "The harness helper did not start. Run 'make k3s-status'." >&2
  failed=true
fi
if "$failed"; then exit 1; fi
echo "Deployed. Run 'make k3s-verify', then open https://$ui_host"
