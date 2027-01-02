#!/bin/bash
# Checks the settings, then installs or updates Pi Roam on the K3s cluster.
# With --keep-secrets it needs no settings, and leaves the ones on the cluster as
# they are. GitHub deploys that way. With --only-download as well, it stops after it has
# downloaded the images. GitHub waits for working agents after that, not before.
# Pi Roam keeps the image that is running, unless IMAGE_DIGEST names another. The same
# goes for the sandboxes and SANDBOX_IMAGE_DIGEST.
set -euo pipefail
shopt -s extglob

NAMESPACE=pi-roam
ROLLOUT_TIMEOUT=10m
SANDBOX_TRIES=120 # The same, with 5 seconds between them

only_downloads=false
case "$*" in
  "") keeps_secrets=false ;;
  --keep-secrets) keeps_secrets=true ;;
  "--keep-secrets --only-download") keeps_secrets=true only_downloads=true ;;
  *) echo "Usage: deploy.sh [--keep-secrets [--only-download]]" >&2; exit 1 ;;
esac

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source ../raspberry_kube/scripts/target.sh
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT
secrets=$staging/secrets

ui_host=roam.$DOMAIN

if ! "$keeps_secrets"; then
  PYTHONPATH=../openhands/src uv run --frozen python -m harness.settings "$ROAM_SETTINGS" "$secrets" \
    --env-file .env.roam --service roam
  if ! grep -qxF "UI_HOST=$ui_host" "$secrets/edge.env"; then
    echo "UI_HOST in .env.roam must be $ui_host, as target.env says." >&2
    exit 1
  fi
  # Tasks go to the first, and the sandboxes can only publish to the target's
  repositories=$(sed -n 's/^GITHUB_REPOSITORIES=//p' "$secrets/github.env")
  if [[ "${repositories%%,*}" != "${REPOSITORY#*/}" ]]; then
    echo "GITHUB_REPOSITORIES in .env.roam must start with ${REPOSITORY#*/}, as target.env says." >&2
    exit 1
  fi
fi
if ! kubectl get node "$AGENT_NODE" > /dev/null; then
  echo "kubectl isn't connected to the cluster that has $AGENT_NODE." >&2
  exit 1
fi

running() { # roam or sandbox, value. Prints one value of what is installed, or nothing
  kubectl get statefulset "$1" -n "$NAMESPACE" --ignore-not-found -o jsonpath="{.spec.template.$2}"
}
# Pods only read most secrets when they start, so a change to one restarts them.
# The Notion settings are read before every pass, so they don't need that.
if "$keeps_secrets"; then
  version=$(running roam 'metadata.annotations.pi-roam/secrets')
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
image=$(running roam 'spec.containers[?(@.name=="roam")].image')
digest=${IMAGE_DIGEST-${image##*@}}
sandbox_image=$(running sandbox 'spec.containers[?(@.name=="sandbox")].image')
sandbox_image=${sandbox_image:-$digest} # None are installed yet
sandbox_digest=${SANDBOX_IMAGE_DIGEST-${sandbox_image##*@}}
for one in "$digest" "$sandbox_digest"; do
  [[ "$one" =~ ^sha256:[0-9a-f]{64}$ ]] && continue
  echo "Which image? Set IMAGE_DIGEST, and SANDBOX_IMAGE_DIGEST for the sandboxes, to the digest that the Pi Roam workflow published." >&2
  exit 1
done
settings=$(./scripts/sandbox-settings.sh)
read -r sandboxes memory cpus <<< "$settings"
./scripts/render.sh "$sandboxes" "$memory" "$cpus" |
  sed "s/SET_BY_DEPLOY/$version/; s/SANDBOX_IMAGE_DIGEST/$sandbox_digest/; s/IMAGE_DIGEST/$digest/" > "$staging/app.yaml"

../openhands/scripts/check-agent-permissions.sh "$NAMESPACE"
kubernetes_api=$(../openhands/scripts/kubernetes-api-address.sh)
blocked=$(./scripts/blocked-addresses.sh)
./scripts/check-sandboxes.sh "$staging/app.yaml" "$sandboxes"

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

# Only once. From then on, they are what the owner chose in Pi Roam
save_settings() {
  local found
  found=$(kubectl get configmap sandbox-settings -n "$NAMESPACE" --ignore-not-found -o name)
  [[ -z "$found" ]] || return 0
  kubectl create configmap sandbox-settings -n "$NAMESPACE" \
    --from-literal="number=$sandboxes" --from-literal="memoryGb=$memory" \
    --from-literal="cpus=$cpus"
}

# Kubernetes refuses the strategy in sandbox.yaml beside the settings that it gave the
# earlier one by itself, and `kubectl apply` doesn't remove those
prepare_sandboxes() {
  local found
  found=$(kubectl get statefulset sandbox -n "$NAMESPACE" --ignore-not-found -o name)
  [[ -n "$found" ]] || return 0
  kubectl patch statefulset sandbox -n "$NAMESPACE" --type merge \
    -p '{"spec": {"updateStrategy": {"type": "OnDelete", "rollingUpdate": null}}}'
}

# Kubernetes leaves the sandboxes to us, see sandbox.yaml, and `rollout status` too
sandbox_version() { # Prints the one they should have, once Kubernetes has seen the change
  local seen
  for _ in {1..30}; do
    seen=$(kubectl get statefulset sandbox -n "$NAMESPACE" -o \
      jsonpath='{.metadata.generation} {.status.observedGeneration} {.status.updateRevision}')
    if [[ "$seen" =~ ^([0-9]+)\ ([0-9]+)\ ([a-z0-9-]+)$ && ${BASH_REMATCH[1]} == "${BASH_REMATCH[2]}" ]]; then
      echo "${BASH_REMATCH[3]}"
      return
    fi
    sleep 1
  done
  echo "Kubernetes didn't say which version the sandboxes should have." >&2
  return 1
}
# Prints the version that a sandbox has, and whether it is ready: "sandbox-5d8f True"
state_of() { # sandbox
  kubectl get pod "$1" -n "$NAMESPACE" --ignore-not-found -o \
    jsonpath='{.metadata.labels.controller-revision-hash} {.status.conditions[?(@.type=="Ready")].status}'
}
restart_sandboxes() {
  local version state index
  version=$(sandbox_version)
  for ((index = 0; index < sandboxes; index++)); do
    state=$(state_of "sandbox-$index")
    # One that isn't there yet starts with the right version
    [[ -z "$state" || "${state%% *}" == "$version" ]] ||
      kubectl delete pod "sandbox-$index" -n "$NAMESPACE" --ignore-not-found --wait=false
  done
}
wait_for_sandboxes() {
  local settings version state index tries
  for ((index = 0; index < sandboxes; index++)); do
    for ((tries = 0; tries < SANDBOX_TRIES; tries++)); do
      # Each time, because the owner can change them meanwhile
      settings=$(./scripts/sandbox-settings.sh)
      ((index < ${settings%% *})) || return 0
      version=$(sandbox_version)
      state=$(state_of "sandbox-$index")
      [[ "$state" != "$version True" ]] || continue 2
      sleep 5
    done
    echo "sandbox-$index didn't start." >&2
    return 1
  done
}

pod_id() { kubectl get pod roam-0 -n "$NAMESPACE" --ignore-not-found -o jsonpath='{.metadata.uid}'; }

kubectl apply -f infra/app/namespace.yaml
../openhands/scripts/pull-images.sh "$NAMESPACE" "$staging/app.yaml" "$AGENT_NODE"
if "$only_downloads"; then exit 0; fi
old_pod=$(pod_id)
if ! "$keeps_secrets"; then save_secrets; fi
save_settings
prepare_sandboxes
# Before the rest, because a pod that starts needs them
./scripts/update-code.sh send "$staging"
SECONDS=0
# One line for each address, or none
print_manifests() {
  awk -v addresses="$blocked" -v api="$kubernetes_api" '
    BEGIN { count = split(addresses, each, " ") }
    /- BLOCKED_ADDRESSES$/ {
      for (i = 1; i <= count; i++) { line = $0; sub(/BLOCKED_ADDRESSES/, each[i] "/32", line); print line }
      next
    }
    { sub(/KUBERNETES_API/, api); print }
  ' "$staging/app.yaml"
}
start_roam() {
  print_manifests | kubectl apply -f - || return 1
  kubectl rollout status -n "$NAMESPACE" statefulset/roam --timeout="$ROLLOUT_TIMEOUT"
}
# First of all, or the new code would stay without a check if something else fails
if ! start_roam; then
  # Pi Roam doesn't start with a plugin that fails. The pod tries again by itself
  ./scripts/update-code.sh undo "$staging"
  # It may also have started with the new ones already, and keeps those until it loads again
  if kubectl rollout status -n "$NAMESPACE" statefulset/roam --timeout="$ROLLOUT_TIMEOUT" &&
    ./scripts/update-code.sh reload "$staging"; then
    echo "Pi Roam runs, with the old plugin and task rules." >&2
  else
    echo "Pi Roam may not run the old plugin and task rules. Look at 'make logs'." >&2
  fi
  exit 1
fi
[[ -z "$old_pod" || "$(pod_id)" == "$old_pod" ]] || echo "Pi Roam restarted, and was away for up to $SECONDS seconds."
./scripts/update-code.sh load "$staging"
restart_sandboxes

kubectl rollout status -n "$NAMESPACE" deployment/login --timeout="$ROLLOUT_TIMEOUT"
kubectl rollout status -n "$NAMESPACE" deployment/hooks --timeout="$ROLLOUT_TIMEOUT"
kubectl rollout status -n "$NAMESPACE" deployment/whisper --timeout="$ROLLOUT_TIMEOUT"
kubectl rollout status -n "$NAMESPACE" deployment/sandbox-manager --timeout="$ROLLOUT_TIMEOUT"
wait_for_sandboxes
for number in {1..5}; do
  kubectl rollout status -n "$NAMESPACE" "deployment/preview-$number" --timeout="$ROLLOUT_TIMEOUT"
done
echo "Deployed. Run 'make verify', then sign in at https://$ui_host"
