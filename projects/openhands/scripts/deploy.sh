#!/bin/bash
# Checks the settings, then installs this folder on the server over SSH.
set -euo pipefail

DNS_ATTEMPTS=60 # 10 minutes, as a missing name can be remembered for a while
SSH_ATTEMPTS=30
PAUSE_SECONDS=10

cd "$(dirname "$0")/.."
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT

PYTHONPATH=src uv run --frozen python -m harness.settings . "$staging/secrets"

server_ip=$(terraform -chdir=infra/tf output -raw server_ip)
ui_host=$(sed -n 's/^UI_HOST=//p' "$staging/secrets/edge.env")

wait_for() { # attempts, description, command...
  local attempts=$1 description=$2
  shift 2
  for ((i = 1; i <= attempts; i++)); do
    if "$@" 2> /dev/null; then return 0; fi
    if ((i == 1)); then echo "Waiting for $description..."; fi
    sleep "$PAUSE_SECONDS"
  done
  echo "Gave up waiting for $description." >&2
  return 1
}

points_to_server() { [[ "$(dig +short A "$ui_host" @1.1.1.1 | tail -n 1)" == "$server_ip" ]]; }
accepts_ssh() {
  ssh -o StrictHostKeyChecking=accept-new -o BatchMode=yes -o ConnectTimeout=5 "ops@$server_ip" true
}

wait_for "$SSH_ATTEMPTS" "the server to accept SSH" accepts_ssh
# Let's Encrypt limits failed attempts, so don't start until the name is right
wait_for "$DNS_ATTEMPTS" "$ui_host to point to $server_ip" points_to_server

cp -R apps infra src "$staging/"
rm -rf "$staging"/apps/*/node_modules "$staging"/apps/*/test
rm -rf "$staging/infra/tf"
find "$staging/src" -name __pycache__ -prune -exec rm -rf {} +

COPYFILE_DISABLE=1 tar --no-xattrs -C "$staging" -czf - . |
  ssh -o StrictHostKeyChecking=accept-new "ops@$server_ip" '
    set -eu
    trap "sudo rm -rf /root/harness-release" EXIT
    sudo rm -rf /root/harness-release
    sudo install -d -m 0700 /root/harness-release
    sudo tar -xzf - --no-same-owner -C /root/harness-release
    sudo bash /root/harness-release/infra/host/install.sh
  '
echo "Deployed. Run 'make verify', then open https://$ui_host"
