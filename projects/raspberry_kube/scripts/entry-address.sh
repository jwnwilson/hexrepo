#!/bin/bash
# Prints the public address that DNS should point at, for the target
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
if [[ $ENTRY == tunnel ]]; then exec ./scripts/tunnel-address.sh; fi

address=${ADDRESS:-}
if [[ -z $address ]]; then
  found=$(kubectl get node "$AGENT_NODE" -o \
    jsonpath='{range .status.addresses[*]}{.type}{" "}{.address}{"\n"}{end}')
  address=$(awk '$1 == "ExternalIP" {print $2; exit}' <<< "$found")
  [[ -n $address ]] || address=$(awk '$1 == "InternalIP" {print $2; exit}' <<< "$found")
fi
python3 -c 'import ipaddress, sys
sys.exit(not ipaddress.IPv4Address(sys.argv[1]).is_global)' "$address" 2> /dev/null ||
  { echo "The server's address isn't a public one. Add ADDRESS=<it> to target.env." >&2; exit 1; }
echo "$address"
