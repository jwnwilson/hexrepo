#!/bin/bash
# Sets up the target's whole cluster, or brings it up to date. Every step can run again,
# and shows what it changes and asks first if that costs money or can't be undone.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
if [[ $ENTRY == tunnel && $TARGET != home ]]; then
  echo "Only home has a tunnel so far. Use ENTRY=direct." >&2
  exit 1
fi
# Also for the steps that use the login as it is: at home, that is the running cluster's
export KUBECONFIG=$NEW_LOGIN

step() { echo; echo "== $1"; "${@:2}"; }
# First, because it fills in settings that the check needs, and costs nothing
if [[ $AUTH != existing ]]; then step "Login" ./scripts/login.sh; fi
step "Settings" ./scripts/check.sh before
if [[ $PROVIDER != existing ]]; then step "Server. Its costs start when you say yes" ./scripts/server.sh; fi
step "Machines" ./scripts/nodes.sh apply
if [[ $ENTRY == direct ]]; then
  # First, because Traefik answers at once, and certificates need the names
  step "DNS" ./scripts/dns.sh
  step "Platform" ./scripts/deploy-platform.sh
else
  step "Platform" ./scripts/deploy-platform.sh
  step "Tunnel" make -s tunnel-deploy INGRESS=traefik
  step "DNS" ./scripts/dns.sh
fi
step "Apps" ./scripts/deploy-apps.sh
echo
if [[ $TARGET == home ]]; then
  echo "Next: steps 8 to 12 in docs/rebuild.md."
else
  echo "Pi Roam: https://roam.$DOMAIN"
  echo "Rancher: https://rancher.$DOMAIN, only from ADMIN_ADDRESSES"
  echo "Next: make verify TARGET=$TARGET, then sign in: docs/new-target.md"
fi
