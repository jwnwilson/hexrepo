#!/bin/bash
# Checks the target's tools, settings and manifests, and its cluster if there is one.
# Changes nothing. With "before", a cluster doesn't have to be there.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
failures=0
report() { # description, command...
  local said
  if said=$("${@:2}" 2>&1); then echo "ok    $1"; return; fi
  echo "FAIL  $1"
  [[ -z $said ]] || tail -5 <<< "$said" | sed 's/^/      /'
  failures=$((failures + 1))
}
has_tools() {
  local tool missing=""
  for tool in kubectl helm docker uv jq dig python3 terraform; do
    command -v "$tool" > /dev/null || missing+=" $tool"
  done
  [[ -z $missing ]] || { echo "Install:$missing"; return 1; }
}
roam_settings() { # Names what is missing, and never shows a value
  (cd ../openhands && PYTHONPATH=src uv run --frozen --quiet python -m harness.settings \
    "$ROAM_SETTINGS" --env-file .env.roam --service roam)
}
renders() { ../pi_roam/scripts/render.sh > /dev/null && kubectl kustomize "infra/traefik/$ENTRY" > /dev/null; }
has_node() { kubectl get node "$AGENT_NODE"; }

echo "$TARGET_NAME: $DOMAIN, with $APPS"
report "the tools are installed" has_tools
report "the manifests can be made" renders
if [[ $TARGET == home ]]; then
  report "every secret of a rebuild is there" ./scripts/check-secrets.sh
else
  report "Pi Roam's settings are complete" roam_settings
fi
if [[ $PROVIDER == existing ]]; then
  report "the machines are listed" test -f "$INVENTORY"
else
  report "the server can be ordered, or is there" ./scripts/terraform.sh server plan
fi
if [[ ${1:-} != before ]]; then
  if [[ $TARGET == home || -f $KUBECONFIG ]]; then
    report "the cluster answers, and has $AGENT_NODE" has_node
  else
    echo "      There is no cluster yet"
  fi
fi
((failures == 0)) || { echo "$failures failed"; exit 1; }
