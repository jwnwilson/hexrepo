#!/bin/bash
# Prints a link that signs one browser in as the owner. It works once, for 10
# minutes, and only after the Auth0 login. Don't share it.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source ../raspberry_kube/scripts/target.sh
ui_host=$(./scripts/setting.sh UI_HOST)
echo "First log in at https://$ui_host, then open this in the same browser:"
kubectl exec -n pi-roam roam-0 -c roam -- pi-roam login --link 2>&1 |
  sed "s#http://127.0.0.1:8799#https://$ui_host#"
