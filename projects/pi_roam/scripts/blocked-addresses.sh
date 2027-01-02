#!/bin/bash
# Prints the addresses that no agent may reach besides the private networks, which the
# policies always block: each node's public ones, and the target's own.
# On a rented server the node's address is public, and its SSH and kubelet answer there.
set -euo pipefail

# shellcheck source=/dev/null
source "$(dirname "$0")/../../raspberry_kube/scripts/target.sh"

nodes=$(kubectl get nodes -o \
  jsonpath='{range .items[*].status.addresses[*]}{.type}{" "}{.address}{"\n"}{end}')
python3 -c '
import ipaddress, sys

private = [ipaddress.ip_network(one) for one in (
    "10.0.0.0/8", "100.64.0.0/10", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
)]
nodes = [line.split() for line in sys.argv[1].splitlines()]
# No policy lets an agent out over IPv6
found = {
    ipaddress.IPv4Address(address)
    for kind, address in nodes
    if kind in ("InternalIP", "ExternalIP") and ":" not in address
}
if not found:
    sys.exit("Cannot look up the addresses of the nodes.")
found |= {ipaddress.IPv4Address(one) for one in sys.argv[2].split()}
print(*sorted(one for one in found if not any(one in net for net in private)))
' "$nodes" "$BLOCKED_ADDRESSES"
