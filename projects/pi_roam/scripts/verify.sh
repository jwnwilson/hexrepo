#!/bin/bash
# Checks the setup from outside, then the agent's limits from inside, then each
# sandbox. A check that can't run counts as failed.
set -uo pipefail

NAMESPACE=pi-roam
PROBE_IMAGE=alpine:3.23

cd "$(dirname "$0")/.." || exit 1
# shellcheck source=/dev/null
source ../raspberry_kube/scripts/target.sh
ui_host=roam.$DOMAIN
settings=$(./scripts/sandbox-settings.sh) || exit 1
sandboxes=${settings%% *}
failures=0

# Looked up, because this repo is public
node_address=$(kubectl get node "$AGENT_NODE" \
  -o jsonpath='{.status.addresses[?(@.type=="InternalIP")].address}' | cut -d ' ' -f 1)
kubernetes_api=$(../openhands/scripts/kubernetes-api-address.sh) || exit 1
[[ "$node_address" =~ ^[0-9.]+$ ]] || { echo "Can't look up $AGENT_NODE's address" >&2; exit 1; }
# A rented server has a public address, and no router of ours in front of it
router=""
private='^(10|192\.168|172\.(1[6-9]|2[0-9]|3[01])|100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7]))\.'
[[ ! "$node_address" =~ $private ]] || router=${node_address%.*}.1
# Not their names: one that isn't found would look like one that is blocked
address_of() { # pod
  local address
  address=$(kubectl get pod "$1" -n "$NAMESPACE" -o jsonpath='{.status.podIP}')
  [[ "$address" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || { echo "Can't look up $1's address" >&2; return 1; }
  echo "$address"
}
roam_address=$(address_of roam-0) || exit 1
manager=$(kubectl get pod -n "$NAMESPACE" -l app=sandbox-manager -o jsonpath='{.items[*].metadata.name}')
manager_address=$(address_of "$manager") || exit 1
sandbox_addresses=()
for ((index = 0; index < sandboxes; index++)); do
  address=$(address_of "sandbox-$index") || exit 1
  sandbox_addresses+=("$address")
done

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
webhook_answers() { # expected status, curl's arguments...
  [[ $(curl -s -o /dev/null -m 15 -w '%{http_code}' "${@:2}" \
    "https://$ui_host/x/superdao.automations/hook/none") == "$1" ]]
}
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
ingress_only_reaches_the_login() {
  ../raspberry_kube/scripts/check-ingress-access.sh "login.$NAMESPACE:4180" roam.pi-roam:8799
}
# 28 also means that it connected and got no answer, as from a busy Whisper
openhands_cannot_reach() { # host:port
  kubectl exec -n openhands canvas-0 -c canvas -- sh -c \
    "curl -fsS -m 10 -o /dev/null https://api.github.com &&
      { connected=\$(curl -s -m 5 -o /dev/null -w '%{time_connect}' http://$1/); code=\$?
        { [ \$code = 7 ] || [ \$code = 28 ]; } && [ \"\$connected\" = 0.000000 ]; }"
}
# Only a refusal or no answer passes. It has no curl or shell tools, but it has Python
whisper_has_no_internet() {
  kubectl exec -n "$NAMESPACE" deployment/whisper -c whisper -- /usr/src/.venv/bin/python3 -c '
import socket, sys
try:
    socket.create_connection(("1.1.1.1", 443), 5)
except (TimeoutError, ConnectionRefusedError):
    sys.exit(0)
sys.exit(1)'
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

# Asked this way, because Rancher ignores `kubectl auth can-i --as`
manager_may_not() { # verb, resource, API group, name
  local request
  request="{apiVersion: authorization.k8s.io/v1, kind: SubjectAccessReview, spec: {
    user: 'system:serviceaccount:$NAMESPACE:sandbox-manager',
    groups: ['system:serviceaccounts', 'system:serviceaccounts:$NAMESPACE', 'system:authenticated'],
    resourceAttributes: {namespace: $NAMESPACE, verb: $1, resource: $2, group: '$3', name: '$4'}}}"
  [[ $(kubectl create -f - -o jsonpath='{.status.allowed}' <<< "$request") == false ]]
}

# As above, for a sandbox
in_sandbox() { # sandbox, container, script
  kubectl exec -n "$NAMESPACE" "$1" -c "$2" -- sh -c "$3"
}
sandbox_is_blocked() { # sandbox, address:port...
  # shellcheck disable=SC2016 # The container expands these, not this script
  local try='! nc -z -w 5 "${one%:*}" "${one#*:}" || exit 1'
  in_sandbox "$1" sandbox "DOCKER_HOST=unix:///run/docker-agent/docker.sock \
    docker run --rm --privileged --pid=host --network=host $PROBE_IMAGE \
    sh -c 'nc -z -w 5 api.github.com 443 || exit 1; for one in ${*:2}; do $try; done'"
}
sandbox_has_no_secrets() {
  local container
  # Whoever has Docker's socket can open what is in `docker` too
  for container in sandbox docker; do
    in_sandbox "$1" "$container" "for one in /etc/roam-key /etc/roam-notion /etc/harness \
      /var/run/secrets/kubernetes.io; do ! test -e \$one || exit 1; done" || return 1
  done
}
accepts_ssh() { in_pod roam "ssh-keyscan -T 10 -p 2222 $1.sandbox | grep -q ssh-ed25519"; }
preview_needs_login() {
  [[ $(curl -s -o /dev/null -m 15 -w '%{http_code}' "https://$1/") =~ ^(302|403)$ ]]
}
check_sandbox() { # index
  local name=sandbox-$1 preview=sandbox-pi-$(($1 + 1)).$DOMAIN other others=()
  for ((other = 0; other < sandboxes; other++)); do
    [[ $other -eq $1 ]] ||
      others+=("${sandbox_addresses[$other]}:2222" "${sandbox_addresses[$other]}:8101")
  done
  [[ -z "$router" ]] ||
    check "$name cannot reach the router" sandbox_is_blocked "$name" "$router:80"
  check "$name cannot reach the node's SSH" sandbox_is_blocked "$name" "$node_address:22"
  check "$name cannot reach the node's kubelet" sandbox_is_blocked "$name" "$node_address:10250"
  check "$name cannot reach the Kubernetes API" sandbox_is_blocked "$name" "$kubernetes_api:6443"
  check "$name cannot reach Pi Roam" sandbox_is_blocked "$name" "$roam_address:8799"
  check "$name cannot reach the sandbox manager" sandbox_is_blocked "$name" "$manager_address:8012"
  [[ ${#others[@]} -eq 0 ]] ||
    check "$name cannot reach the other sandboxes" sandbox_is_blocked "$name" "${others[@]}"
  check "$name holds none of the server's secrets" sandbox_has_no_secrets "$name"
  check "$name accepts SSH from Pi Roam" accepts_ssh "$name"
  wait_for_certificate "$preview"
  check "$name has a preview with a valid certificate" curl -sS -o /dev/null -m 15 "https://$preview/"
  check "$name has a preview that needs the login" preview_needs_login "$preview"
}

# After a first install, a certificate can need a few minutes
wait_for_certificate() { # host
  for _ in {1..18}; do
    curl -s -o /dev/null -m 10 "https://$1/" && break
    sleep 10
  done
}
wait_for_certificate "$ui_host"

check "certificate is valid" curl -sS -o /dev/null -m 15 "https://$ui_host/"
for path in / /healthz /chord /_pi-roam/signed-in /_pi-roam/sign-in/owner/ \
  /_pi-roam/sign-in/auth0/ /x/superdao.automations/; do
  check "$path needs login" needs_login "$path"
done
# Pi Roam's own answer, so this also shows that calls get that far
check "webhooks need their secret" webhook_answers 401 -X POST
check "nothing but webhooks goes round the login" webhook_answers 405

check "Pi Roam accepts its public name" answers "$ui_host" 200
check "Pi Roam refuses other names" answers other.example 403
check "the ingress only reaches the login" ingress_only_reaches_the_login
check "Pi Roam reaches Whisper" in_pod roam "timeout 5 bash -c '</dev/tcp/whisper/10300'"
check "Whisper cannot reach the internet" whisper_has_no_internet
if [[ " $APPS " == *" openhands "* ]]; then
  check "OpenHands cannot reach Pi Roam" openhands_cannot_reach roam.pi-roam:8799
  check "OpenHands cannot reach Whisper" openhands_cannot_reach whisper.pi-roam:10300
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
fi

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
check "agent cannot open another pod, such as the sandbox manager" in_pod roam \
  "test \"\$(kubectl auth can-i create pods/exec -n $NAMESPACE)\" = no"
check "the sandbox manager answers Pi Roam" in_pod roam \
  "curl -fsS -m 30 http://sandbox-manager:8012/sandboxes"
check "the sandbox manager cannot read secrets" manager_may_not get secrets "" ""
check "the sandbox manager cannot change Pi Roam" manager_may_not patch statefulsets apps roam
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
[[ -z "$router" ]] ||
  check "agent cannot reach the router" is_blocked "$router" 80
check "agent cannot reach the node's SSH" is_blocked "$node_address" 22
check "agent cannot reach the node's kubelet" is_blocked "$node_address" 10250
check "agent cannot reach the control plane's SSH" is_blocked "$kubernetes_api" 22
check "agent cannot reach the control plane's kubelet" is_blocked "$kubernetes_api" 10250

for ((index = 0; index < sandboxes; index++)); do
  check_sandbox "$index"
done

[[ $failures -eq 0 ]] || { echo "$failures failed"; exit 1; }
