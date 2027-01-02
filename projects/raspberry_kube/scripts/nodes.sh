#!/bin/bash
# Turns the target's machines into a K3s cluster, or shows what that would change.
# Usage: nodes.sh check | apply
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
ANSIBLE_PLAYBOOK=(uvx --from "ansible-core==${ANSIBLE:?Run it with make}" ansible-playbook)

if [[ ! -f $INVENTORY ]]; then
  echo "There is no $INVENTORY. Copy the example, and fill in your machines:" >&2
  if [[ $TARGET == home ]]; then echo "infra/nodes/inventory.example.yaml"; else echo "targets/example/inventory.yaml"; fi >&2
  exit 1
fi
# shellcheck disable=SC2086 # One argument for each address
settings=$(python3 -c 'import json, sys
login, node, entry, *addresses = sys.argv[1:]
firewall = {"firewall_addresses": addresses} if entry == "direct" else {}
print(json.dumps({"kubeconfig": login, "agent_node": node} | firewall))' \
  "$NEW_LOGIN" "$AGENT_NODE" "$ENTRY" $ADMIN_ADDRESSES)
options=()
case "${1:-}" in
  check) options=(--check --diff) ;;
  apply)
    grep -E '^ +[a-z0-9-]+:$|ansible_host' "$INVENTORY"
    confirm "This installs K3s on the machines above, and may restart them." || exit 1 ;;
  *) echo "Usage: nodes.sh check | apply" >&2; exit 2 ;;
esac
# A server that was just made has an address that this computer doesn't know, or knows as
# another server's. Its key is kept beside its other files
if [[ $PROVIDER != existing ]]; then
  export ANSIBLE_SSH_COMMON_ARGS="-o UserKnownHostsFile='$TARGET_FOLDER/known_hosts' -o StrictHostKeyChecking=accept-new"
fi
cd infra/nodes
"${ANSIBLE_PLAYBOOK[@]}" -i "$INVENTORY" -e "$settings" playbook.yaml ${options[@]+"${options[@]}"}
