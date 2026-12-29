#!/bin/bash
# Checks the settings, then installs this folder on the server over SSH.
set -euo pipefail

cd "$(dirname "$0")/.."
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT

PYTHONPATH=src uv run --frozen python -m harness.settings . "$staging/secrets"

server_ip=$(terraform -chdir=infra/tf output -raw server_ip)
ui_host=$(sed -n 's/^UI_HOST=//p' "$staging/secrets/edge.env")

# Let's Encrypt limits failed attempts, so don't start until the name is right
dns_ip=$(dig +short A "$ui_host" @1.1.1.1 | tail -n 1)
if [[ "$dns_ip" != "$server_ip" ]]; then
  echo "$ui_host does not point to $server_ip yet. Run make apply, wait a few minutes, then try again." >&2
  exit 1
fi

cp -R infra src "$staging/"
rm -rf "$staging/infra/tf"
find "$staging/src" -name __pycache__ -prune -exec rm -rf {} +

COPYFILE_DISABLE=1 tar --no-xattrs -C "$staging" -czf - . |
  ssh -o StrictHostKeyChecking=accept-new "ops@$server_ip" '
    set -eu
    sudo rm -rf /root/harness-release
    sudo install -d -m 0700 /root/harness-release
    sudo tar -xzf - --no-same-owner -C /root/harness-release
    status=0
    sudo bash /root/harness-release/infra/host/install.sh || status=$?
    sudo rm -rf /root/harness-release
    exit $status
  '
echo "Deployed. Run 'make verify', then open https://$ui_host"
