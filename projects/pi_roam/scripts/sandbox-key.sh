#!/bin/bash
# Saves the public keys that Pi Roam made for its sandboxes, so that it can sign in
# to them. Each sandbox accepts only its own, about a minute later.
set -euo pipefail

NAMESPACE=pi-roam
MOST=5
# One whole ed25519 key, and perhaps a comment. Options before it could run a command
PUBLIC_KEY='^(ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43})( [A-Za-z0-9@._-]+)?$'

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source ../raspberry_kube/scripts/target.sh
settings=$(./scripts/sandbox-settings.sh)
number=${settings%% *}

entries=()
missing=""
# Also of those that are off, which keep theirs for when they are back
for ((index = 0; index < MOST; index++)); do
  sandbox=sandbox-$index
  key=$(./scripts/sandbox-status.sh "$sandbox" publicKey)
  if [[ -z "$key" ]]; then
    ((index >= number)) || missing+=" $sandbox"
  elif [[ "$key" =~ $PUBLIC_KEY ]]; then
    entries+=("--from-literal=$sandbox=${BASH_REMATCH[1]}")
  else
    echo "What Pi Roam has for $sandbox isn't one ed25519 public key. Nothing was changed." >&2
    exit 1
  fi
done
if [[ -n "$missing" ]]; then
  echo "Without a key:$missing. In Pi Roam, add each as an SSH machine that uses" \
    "Pi's own key, then run this again." >&2
fi
if [[ ${#entries[@]} -eq 0 ]]; then
  echo "There is no key to save, so nothing was changed." >&2
  exit 1
fi

kubectl create configmap sandbox-keys -n "$NAMESPACE" "${entries[@]}" --dry-run=client -o yaml |
  kubectl apply -f -
echo "Saved the keys of ${#entries[@]} sandboxes. In a minute, use 'Test connection' in Pi Roam."
