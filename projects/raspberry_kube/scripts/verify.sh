#!/bin/bash
# Checks the target's nodes, apps, certificates, sites and agents. Only creates a small
# test pod, which it deletes.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
# shellcheck source=/dev/null
source scripts/target.sh
failed=0
step() { echo "$1"; "${@:2}" || failed=1; }
step "The cluster" ./scripts/check-cluster.sh
if [[ " $APPS " == *" openhands "* ]]; then
  step "OpenHands" make -s -C ../openhands k3s-verify k3s-claude-status
fi
step "Pi Roam" ../pi_roam/scripts/verify.sh
if [[ " $APPS " == *" openhands "* ]]; then
  step "What the agents may do" ./scripts/agent-access-verify.sh
fi
((failed == 0)) || { echo "Something failed. See the lines above."; exit 1; }
echo "Everything works."
