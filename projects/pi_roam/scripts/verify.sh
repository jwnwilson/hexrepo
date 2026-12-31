#!/bin/bash
# Checks the setup from outside, then the agent's limits from inside.
set -uo pipefail

NAMESPACE=pi-roam
NODE=desktop-worker-01
PROBE_IMAGE=alpine:3.23

cd "$(dirname "$0")/.." || exit 1
ui_host=$(sed -n 's/^    - host: //p' infra/app/ingress.yaml)
failures=0

# Looked up, because this repo is public
node_address=$(kubectl get node "$NODE" \
  -o jsonpath='{.status.addresses[?(@.type=="InternalIP")].address}' | cut -d ' ' -f 1)
kubernetes_api=$(../openhands/scripts/kubernetes-api-address.sh) || exit 1
[[ "$node_address" =~ ^[0-9.]+$ ]] || { echo "Can't look up $NODE's address" >&2; exit 1; }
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
ingress_only_reaches_the_login() {
  ../raspberry_kube/scripts/check-ingress-access.sh "login.$NAMESPACE:4180" roam.pi-roam:8799
}
openhands_cannot_reach_it() {
  kubectl exec -n openhands canvas-0 -c canvas -- sh -c \
    "curl -fsS -m 10 -o /dev/null https://api.github.com && $unreachable"
}

# With the right name and email, from the containers that the agent starts. That
# the owner can sign in is not checked here: only the login can ask, so do it by hand.
cannot_sign_in() { # command that runs a script
  local request="wget -S -O /dev/null -T 10 --post-data= --header \"Host: $ui_host\""
  request+=" --header \"X-Forwarded-Email: \$OWNER\" http://\$ADDRESS:8799/_pi-roam/sign-in/auth0/"
  in_pod roam "OWNER=\$(cat /etc/roam-key/OWNER_EMAIL) ADDRESS=\$(hostname -i | cut -d ' ' -f 1)
    test -n \"\$OWNER\" && docker run --rm $1 -e OWNER=\$OWNER -e ADDRESS=\$ADDRESS \
      $PROBE_IMAGE sh -c '$request 2>&1' | grep -q 'HTTP/1.1 403'"
}

# After a first install, the certificate can need a few minutes
for _ in {1..18}; do
  curl -s -o /dev/null -m 10 "https://$ui_host/" && break
  sleep 10
done

check "certificate is valid" curl -sS -o /dev/null -m 15 "https://$ui_host/"
for path in / /healthz /chord /_pi-roam/signed-in /_pi-roam/sign-in/owner/ \
  /_pi-roam/sign-in/auth0/; do
  check "$path needs login" needs_login "$path"
done

check "Pi Roam accepts its public name" answers "$ui_host" 200
check "Pi Roam refuses other names" answers other.example 403
check "the ingress only reaches the login" ingress_only_reaches_the_login
check "OpenHands cannot reach Pi Roam" openhands_cannot_reach_it
# OpenHands is deployed separately, and may still have the version without it
if [[ $(kubectl get service board -n openhands -o jsonpath='{.spec.ports[*].port}') == *8011* ]]; then
  check "the Approve button reaches the service that approves" in_pod roam \
    "curl -fsS -m 10 http://board.openhands:8011/approvals/health"
else
  echo "skip  the Approve button: OpenHands has no approval service yet. Run this again after its deploy"
fi
check "nothing else there answers" in_pod roam \
  "! curl -s -m 5 http://board.openhands:8010/board-api/health"
check "agent cannot see the key that approves" in_pod roam "! test -e /etc/approver"

check "agent has a GitHub token" in_pod roam "test -s /run/harness/github-token"
check "agent has the Claude key" in_pod roam "test -s /etc/roam-key/ANTHROPIC_API_KEY"
check "agent has its own Docker" in_pod roam "docker info"
check "Docker sees the agent's projects" in_pod roam \
  "f=\$(mktemp -p ~/projects) && docker run --rm -v ~/projects:/p $PROBE_IMAGE test -f /p/\$(basename \$f); r=\$?; rm -f \$f; exit \$r"
check "agent cannot see the GitHub App's key" in_pod roam "! ls /etc/harness"
check "agent can sign in to Kubernetes" in_pod roam \
  "kubectl auth whoami | grep -q system:serviceaccount:$NAMESPACE:agent"
check "agent cannot read Kubernetes secrets" in_pod roam \
  "test \"\$(kubectl auth can-i get secrets -n $NAMESPACE)\" = no"
for name in docker github-token; do
  check "$name has no Kubernetes login" in_pod "$name" "! ls /var/run/secrets/kubernetes.io"
done
check "agent's containers cannot sign in as the owner" cannot_sign_in ""
check "nor can they from Docker's own network" cannot_sign_in --network=host
check "agent is not root" in_pod roam "test \$(id -u) = 10001"
check "root in the pod is not root on the node" in_pod docker \
  "test \$(id -u) != 0 && ! grep -qE '^ *0 +0 ' /proc/self/uid_map"
check "agent's Docker cannot change the node" as_docker_root \
  "! ( : >> /proc/sys/kernel/panic ) 2> /dev/null"
check "agent cannot reach the router" is_blocked "$router" 80
check "agent cannot reach the node's SSH" is_blocked "$node_address" 22
check "agent cannot reach the node's kubelet" is_blocked "$node_address" 10250
check "agent cannot reach the control plane's SSH" is_blocked "$kubernetes_api" 22
check "agent cannot reach the control plane's kubelet" is_blocked "$kubernetes_api" 10250

[[ $failures -eq 0 ]] || { echo "$failures failed"; exit 1; }
