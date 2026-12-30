#!/bin/bash
# Checks the setup from outside, then the agent's limits from inside.
set -uo pipefail

NAMESPACE=pi-roam
NODE=desktop-worker-01
PROBE_IMAGE=alpine:3.23

cd "$(dirname "$0")/.." || exit 1
ui_host=$(./scripts/setting.sh UI_HOST) || exit 1
failures=0

# Looked up, because this repo is public
address_of() { # node selector...
  kubectl get nodes "$@" -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}' |
    cut -d ' ' -f 1
}
node_address=$(address_of -l "kubernetes.io/hostname=$NODE")
control_plane=$(address_of -l node-role.kubernetes.io/control-plane)
cluster_api=$(kubectl get service kubernetes -n default -o jsonpath='{.spec.clusterIP}')
for address in "$node_address" "$control_plane" "$cluster_api"; do
  [[ "$address" =~ ^[0-9.]+$ ]] || { echo "Can't look up the cluster's addresses" >&2; exit 1; }
done
router=${node_address%.*}.1

check() { # description, command...
  local description=$1
  shift
  if "$@" > /dev/null 2>&1; then
    echo "ok    $description"
  else
    echo "FAIL  $description"
    failures=$((failures + 1))
  fi
}

status_of() { curl -s -o /dev/null -m 15 -w '%{http_code}' "https://$ui_host$1"; }
# Not 401, which Pi Roam's page takes as "signed out"
needs_login() { [[ $(status_of "$1") =~ ^(302|403)$ ]]; }
# Commands run inside the pod, negations included, so a lost connection fails
in_pod() { # container, script
  kubectl exec -n "$NAMESPACE" roam-0 -c "$1" -- sh -c "$2"
}
answers() { # host name, expected status
  in_pod roam "test \$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: $1' http://127.0.0.1:8799/) = $2"
}
# The most powerful container the agent can start
as_docker_root() {
  in_pod roam "docker run --rm --privileged --pid=host --network=host $PROBE_IMAGE sh -c '$1'"
}
is_blocked() { # address, port. GitHub first, to prove the network itself works
  as_docker_root "nc -z -w 5 api.github.com 443 && ! nc -z -w 5 $1 $2"
}
# In curl, 7 is "refused" and 28 is "timed out". Pi Roam answers 403 to a pod
# name, so only a failed connection counts.
# shellcheck disable=SC2016 # The pod expands these, not this script
unreachable='{ curl -s -m 5 http://roam.pi-roam:8799/; code=$?; [ $code = 7 ] || [ $code = 28 ]; }'
# Reaching the login first proves that the network itself works
ingress_only_reaches_the_login() {
  kubectl exec -n default deploy/ingress-nginx-controller -- sh -c \
    "curl -fsS -m 5 http://login.$NAMESPACE:4180/ping && $unreachable"
}
openhands_cannot_reach_it() {
  kubectl exec -n openhands canvas-0 -c canvas -- sh -c \
    "curl -fsS -m 10 -o /dev/null https://api.github.com && $unreachable"
}

# After a first install, the certificate can need a few minutes
for _ in {1..18}; do
  curl -s -o /dev/null -m 10 "https://$ui_host/" && break
  sleep 10
done

check "certificate is valid" curl -sS -o /dev/null -m 15 "https://$ui_host/"
for path in / /healthz /chord /_pi-roam/signed-in /_pi-roam/sign-in/owner/; do
  check "$path needs login" needs_login "$path"
done

check "Pi Roam accepts its public name" answers "$ui_host" 200
check "Pi Roam refuses other names" answers other.example 403
check "the ingress only reaches the login" ingress_only_reaches_the_login
check "OpenHands cannot reach Pi Roam" openhands_cannot_reach_it

check "agent has a GitHub token" in_pod roam "test -s /run/harness/github-token"
check "agent has the Claude key" in_pod roam "test -s /etc/roam-key/ANTHROPIC_API_KEY"
check "agent has its own Docker" in_pod roam "docker info"
check "Docker sees the agent's projects" in_pod roam \
  "f=\$(mktemp -p ~/projects) && docker run --rm -v ~/projects:/p $PROBE_IMAGE test -f /p/\$(basename \$f); r=\$?; rm -f \$f; exit \$r"
check "agent cannot see the GitHub App's key" in_pod roam "! ls /etc/harness"
check "agent has no Kubernetes login" in_pod roam "! ls /var/run/secrets/kubernetes.io"
check "agent is not root" in_pod roam "test \$(id -u) = 10001"
check "root in the pod is not root on the node" in_pod docker \
  "test \$(id -u) != 0 && ! grep -qE '^ *0 +0 ' /proc/self/uid_map"
check "agent's Docker cannot change the node" as_docker_root \
  "! ( : >> /proc/sys/kernel/panic ) 2> /dev/null"
check "agent cannot reach the router" is_blocked "$router" 80
check "agent cannot reach the node's SSH" is_blocked "$node_address" 22
check "agent cannot reach the Kubernetes API" is_blocked "$control_plane" 6443
check "agent cannot reach the API inside the cluster" is_blocked "$cluster_api" 443

[[ $failures -eq 0 ]] || { echo "$failures failed"; exit 1; }
