#!/bin/bash
# Checks that a rebuilt cluster has everything: nodes, apps, certificates, and every
# site through the tunnel. Only reads, so it is safe on any cluster.
# shellcheck disable=SC2016 # jq reads what is in single quotes
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
# Must be there. Everything else that is there must work too
APPS_OF_ALL="
  traefik/traefik
  cert-manager/cert-manager
  cattle-system/rancher
  pi-roam/roam
  pi-roam/login
"
APPS_OF_TUNNEL="
  frp/frpc
"
APPS_OF_MONITORING="
  cattle-monitoring-system/rancher-monitoring-operator
  cattle-monitoring-system/rancher-monitoring-grafana
  cattle-monitoring-system/prometheus-rancher-monitoring-prometheus
"
APPS_OF_OPENHANDS="
  openhands/canvas
  openhands/login
  openhands/sandbox-login
  openhands/board
  openhands/harness-helper
"
APPS_OF_LLM="
  default/llm-api
  default/llm-api-db
  default/temporal
  default/temporal-db
  default/temporal-ui
  default/temporal-worker
"
APPS_OF_AIPET="
  default/aipet-server
"
needed=$APPS_OF_ALL
sites=""
[[ $ENTRY != tunnel ]] || needed+=$APPS_OF_TUNNEL
[[ $MONITORING != true ]] || needed+=$APPS_OF_MONITORING
if [[ " $APPS " == *" openhands "* ]]; then needed+=$APPS_OF_OPENHANDS sites+=" ../openhands/infra/k3s/app"; fi
if [[ " $OTHER_APPS " == *" aipet "* ]]; then needed+=$APPS_OF_AIPET sites+=" ../aipet/infra/k3s/app"; fi
if [[ " $OTHER_APPS " == *" llm_training_service "* ]]; then
  needed+=$APPS_OF_LLM sites+=" ../llm_training_service/infra/k3s/app"
fi
# A GitHub runner doesn't have the real one. It has the same names
[[ -e $INVENTORY || $TARGET != home ]] || INVENTORY=infra/nodes/inventory.example.yaml

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
failures=0
pass() { echo "ok    $1"; }
fail() { echo "FAIL  $1"; failures=$((failures + 1)); }
report() { # description, command that prints what is wrong, one on each line
  local problem problems
  problems=$("${@:2}") || problems="this could not be checked"
  [[ -n $problems ]] || { pass "$1"; return; }
  while IFS= read -r problem; do fail "$1: $problem"; done <<< "$problems"
}

# First, so that a cluster that doesn't answer never passes
kubectl get nodes -o json > "$work/nodes"
kubectl get deployments,statefulsets,daemonsets -A -o json > "$work/apps"
kubectl get certificates -A -o json > "$work/certificates"
echo "Checking $(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}')"

# Only names, labels and taints. The passwords in it are never looked up
uv run --quiet --no-project --with pyyaml==6.0.3 python - "$INVENTORY" > "$work/expected" << 'PYTHON'
import json, sys, yaml

groups = yaml.safe_load(open(sys.argv[1]))["cluster"]["children"].values()
print(json.dumps({
    name: {
        "labels": (settings or {}).get("node_labels", []),
        "taints": (settings or {}).get("node_taints", []),
    }
    for group in groups for name, settings in (group.get("hosts") or {}).items()
}))
PYTHON
report "every node is ready, with its labels and taints" jq -r --slurpfile expected "$work/expected" '
  (.items | map({key: .metadata.name, value: .}) | from_entries) as $nodes
  | $expected[0] | to_entries[] | .key as $name | $nodes[$name] as $node
  | if $node == null then "\($name) is missing"
    elif any($node.status.conditions[]?; .type == "Ready" and .status == "True") | not then "\($name) is not ready"
    else ((.value.labels - [$node.metadata.labels // {} | to_entries[] | "\(.key)=\(.value)"])
      + (.value.taints - [$node.spec.taints // [] | .[]
          | .key + (if (.value // "") == "" then "" else "=" + .value end) + ":" + .effect]))
      | select(length > 0) | "\($name) lacks \(join(", "))"
    end' "$work/nodes"

# "make temporal-down" leaves an app installed, but with no copies
jq -r '.items[] | select(.kind == "DaemonSet" or .spec.replicas != 0)
  | "\(.metadata.namespace)/\(.metadata.name)"' "$work/apps" > "$work/names"
missing() { for app in $needed; do grep -qx "$app" "$work/names" || echo "$app"; done; }
report "every app is installed, and not paused" missing
report "everything installed is running" jq -r '.items[]
  | (if .kind == "DaemonSet" then [.status.numberReady, .status.desiredNumberScheduled]
     else [.status.readyReplicas, .spec.replicas] end | map(. // 0)) as [$ready, $wanted]
  | select($ready < $wanted) | "\(.metadata.namespace)/\(.metadata.name) has \($ready) of \($wanted)"' "$work/apps"
report "every certificate is ready" jq -r 'if .items == [] then "there are no certificates" else .items[]
  | select(any(.status.conditions[]?; .type == "Ready" and .status == "True") | not)
  | "\(.metadata.namespace)/\(.metadata.name)" end' "$work/certificates"

if address=$(./scripts/entry-address.sh); then
  pass "the cluster has a public address"
  # Browsers don't trust test certificates, and curl doesn't either
  trust=()
  [[ $CERTIFICATES == real ]] || trust=(-k)
  # shellcheck disable=SC2086 # One argument for each folder
  hosts=$(./scripts/names.sh
    [[ -z $sites ]] || grep -rhoE '^ +- host: .+' $sites | sed 's/.*host: //; s/"//g' | sort)
  for site in $hosts; do
    # Asked elsewhere, because /etc/hosts and the home network can answer differently
    found=$(dig +short @1.1.1.1 "$site" A | grep -E '^[0-9.]+$' | sort -u) || found=""
    # At the cluster, whatever DNS says. curl fails for a bad certificate too
    status=$(curl -s ${trust[@]+"${trust[@]}"} -o /dev/null -m 20 --resolve "$site:443:$address" -w '%{http_code}' "https://$site/") ||
      status="nothing usable, or has a bad certificate"
    if [[ $found != "$address" ]]; then fail "$site: DNS doesn't point at the cluster"
    elif [[ ! $status =~ ^[234] ]]; then fail "$site answers $status"
    elif [[ $CERTIFICATES == test ]]; then pass "$site answers, with a test certificate"
    else pass "$site answers, with a valid certificate"; fi
  done
else
  fail "the cluster has a public address, so no site was checked"
fi

((failures == 0)) || { echo "$failures failed"; exit 1; }
echo "Everything is there."
