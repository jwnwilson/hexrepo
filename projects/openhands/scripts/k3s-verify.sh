#!/bin/bash
# Checks the K3s setup from outside, then the agent's limits from inside.
set -uo pipefail

NAMESPACE=openhands
PROBE_IMAGE=alpine:3.23
NODE=desktop-worker-01

cd "$(dirname "$0")/.." || exit 1
ui_host=$(sed -n 's/^    - host: //p' infra/k3s/app/ingress.yaml)
failures=0

# Looked up, because this repo is public
kubernetes_api=$(./scripts/kubernetes-api-address.sh) || exit 1
node_address=$(kubectl get node "$NODE" \
  -o jsonpath='{.status.addresses[?(@.type=="InternalIP")].address}' | cut -d ' ' -f 1)
[[ "$node_address" =~ ^[0-9.]+$ ]] || { echo "Can't look up $NODE's address" >&2; exit 1; }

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
needs_login() { [[ $(status_of "$1") =~ ^(302|401|403)$ ]]; }
url_needs_login() { [[ $(curl -s -o /dev/null -m 15 -w '%{http_code}' "$1") =~ ^(302|401|403)$ ]]; }
# Commands run inside the pod, negations included, so a lost connection fails
in_pod() { # container, script
  kubectl exec -n "$NAMESPACE" canvas-0 -c "$1" -- sh -c "$2"
}
in_helper() { # container, script
  kubectl exec -n "$NAMESPACE" deploy/harness-helper -c "$1" -- sh -c "$2"
}
# The most powerful container the agent can start
as_docker_root() {
  in_pod canvas "docker run --rm --privileged --pid=host --network=host $PROBE_IMAGE sh -c '$1'"
}
# GitHub first, to prove the network itself works. Each outcome has its own exit
# code, so a network blip doesn't look like a hole in the block.
NO_NETWORK=3
REACHED=4
check_blocked() { # name, address:port
  as_docker_root "nc -z -w 5 api.github.com 443 || exit $NO_NETWORK
    nc -z -w 5 ${2%:*} ${2#*:} && exit $REACHED; exit 0" > /dev/null 2>&1
  case $? in
    0) echo "ok    agent cannot reach $1"; return ;;
    "$REACHED") echo "FAIL  agent reached $1, which should be blocked" ;;
    "$NO_NETWORK") echo "FAIL  could not check $1: GitHub did not answer, so the network may be down. Run again" ;;
    *) echo "FAIL  could not check $1: kubectl or Docker failed" ;;
  esac
  failures=$((failures + 1))
}
others_cannot_reach_openhands() {
  ../raspberry_kube/scripts/check-ingress-access.sh "login.$NAMESPACE:4180" \
    "canvas.$NAMESPACE:8000" "sandbox.$NAMESPACE:8101" "board.$NAMESPACE:8010" "board.$NAMESPACE:8011"
}

pod_address=$(kubectl get pod canvas-0 -n "$NAMESPACE" -o jsonpath='{.status.podIP}')
service_address=$(kubectl get service canvas -n "$NAMESPACE" -o jsonpath='{.spec.clusterIP}')
[[ "$pod_address $service_address" =~ ^[0-9.]+\ [0-9.]+$ ]] ||
  { echo "Can't look up OpenHands' addresses" >&2; exit 1; }

# After a first install, the certificate can need a few minutes
for _ in {1..18}; do
  curl -s -o /dev/null -m 10 "https://$ui_host/" && break
  sleep 10
done

check "certificate is valid" curl -sS -o /dev/null -m 15 "https://$ui_host/"
for path in / /api/settings /api/automation/v1 /vscode/ /sockets /board-api/ask; do
  check "$path needs login" needs_login "$path"
done

for number in 1 2 3; do
  sandbox=https://sandbox-$number.${ui_host#*.}/
  check "$sandbox needs login" url_needs_login "$sandbox"
done

check "OpenHands accepts its public name" in_pod canvas \
  "curl -fsS -o /dev/null -H 'Host: $ui_host' http://127.0.0.1:8000/"
check "OpenHands still needs its own key" in_pod canvas \
  "test \$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: $ui_host' http://127.0.0.1:8000/api/settings) = 401"
check "a new browser connects without asking for the key" in_pod canvas \
  "curl -fsS -H 'Host: $ui_host' http://127.0.0.1:8000/canvas/ | grep -q __AGENT_CANVAS_SESSION_API_KEY__="
check "other pods cannot reach OpenHands, a sandbox or the task board" others_cannot_reach_openhands

check "agent has a GitHub token" in_pod canvas "test -s /run/harness/github-token"
check "agent has its own Docker" in_pod canvas "docker info"
check "agent cannot see the GitHub App's key" in_pod canvas "! ls /etc/harness"
check "agent cannot see the Notion settings" in_pod canvas \
  "! test -e /etc/notion && ! test -e /var/lib/notion-station"
check "agent can sign in to Kubernetes" in_pod canvas \
  "kubectl auth whoami | grep -q system:serviceaccount:$NAMESPACE:agent"
check "agent cannot read Kubernetes secrets" in_pod canvas \
  "test \"\$(kubectl auth can-i get secrets -n $NAMESPACE)\" = no"
for name in docker github-token; do
  check "$name has no Kubernetes login" in_pod "$name" "! ls /var/run/secrets/kubernetes.io"
done
check "harness helper has no Kubernetes login" in_helper harness-helper "! ls /var/run/secrets/kubernetes.io"
check "agent cannot become root" in_pod canvas "! sudo -n true"
check "root in the pod is not root on the node" in_pod docker \
  "test \$(id -u) != 0 && ! grep -qE '^ *0 +0 ' /proc/self/uid_map"
check "agent's Docker cannot change the node" as_docker_root \
  "! ( : >> /proc/sys/kernel/panic ) 2> /dev/null"
check_blocked "the page with the key" "$pod_address:8000"
check_blocked "that page through its service" "$service_address:8000"
check_blocked "the router" "${node_address%.*}.1:80"
check_blocked "the node's SSH" "$node_address:22"
check_blocked "the node's kubelet" "$node_address:10250"
check_blocked "the control plane's SSH" "$kubernetes_api:22"
check_blocked "the control plane's kubelet" "$kubernetes_api:10250"

# Running first, or "cannot reach" would prove nothing
check "task board is running" kubectl rollout status -n "$NAMESPACE" deployment/board --timeout=10s
check "task board can read its Notion settings" kubectl exec -n "$NAMESPACE" deploy/board -c board -- \
  sh -c "! test -e /etc/notion/NOTION_TOKEN || test -r /etc/notion/NOTION_TOKEN"
check "task board can save the chosen view" kubectl exec -n "$NAMESPACE" deploy/board -c board -- test -w /var/lib/notion-view
board_address=$(kubectl get service board -n "$NAMESPACE" -o jsonpath='{.spec.clusterIP}')
check_blocked "the task board" "$board_address:8010"
check "approval service answers" kubectl exec -n "$NAMESPACE" deploy/board -c board -- \
  curl -fsS -m 10 http://127.0.0.1:8011/approvals/health
check "approval service can read its key, if it has one" kubectl exec -n "$NAMESPACE" deploy/board -c approver -- \
  sh -c "! test -e /etc/approver/key/approver-app.pem || test -r /etc/approver/key/approver-app.pem"
check "task board cannot see that key" kubectl exec -n "$NAMESPACE" deploy/board -c board -- \
  sh -c "! test -e /etc/approver"
check_blocked "the approval service" "$board_address:8011"

check "harness helper is running" kubectl rollout status -n "$NAMESPACE" deployment/harness-helper --timeout=10s
check "harness helper can reach OpenHands" in_helper harness-helper \
  "curl -fsS -m 10 -o /dev/null -H 'Host: $ui_host' \"\$OPENHANDS_URL/\""
check "harness helper has a GitHub token" in_helper harness-helper "test -s /run/harness/github-token"
check "harness helper can save its records" in_helper harness-helper "test -w /var/lib/notion-station"
check "harness helper can read its Notion settings, if it has any" in_helper harness-helper \
  "! test -e /etc/notion/NOTION_TOKEN || test -r /etc/notion/NOTION_TOKEN"
check "harness helper can read the key that approves, if it has one" in_helper harness-helper \
  "! test -e /etc/approver/key/approver-app.pem || test -r /etc/approver/key/approver-app.pem"
check "agent cannot see that key" in_pod canvas "! test -e /etc/approver"
check "agent cannot open the harness helper" in_pod canvas \
  "test \"\$(kubectl auth can-i create pods --subresource=exec -n $NAMESPACE)\" = no"

[[ $failures -eq 0 ]] || { echo "$failures failed"; exit 1; }
