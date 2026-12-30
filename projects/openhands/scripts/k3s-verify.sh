#!/bin/bash
# Checks the K3s setup from outside, then the agent's limits from inside.
set -uo pipefail

NAMESPACE=openhands
PROBE_IMAGE=alpine:3.23
ROUTER=192.168.1.1:80
NODE_SSH=192.168.1.189:22
API_ON_LAN=192.168.1.47:6443
API_IN_CLUSTER=10.43.0.1:443

cd "$(dirname "$0")/.." || exit 1
ui_host=$(ENV_FILE=.env.k3s ./scripts/setting.sh UI_HOST) || exit 1
failures=0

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
# The most powerful container the agent can start
as_docker_root() {
  in_pod canvas "docker run --rm --privileged --pid=host --network=host $PROBE_IMAGE sh -c '$1'"
}
is_blocked() { # address:port. GitHub first, to prove the network itself works
  as_docker_root "nc -z -w 5 api.github.com 443 && ! nc -z -w 5 ${1%:*} ${1#*:}"
}
# In curl, 7 is "refused" and 28 is "timed out". Reaching the login first proves
# that the network itself works.
others_cannot_reach_openhands() {
  kubectl exec -n default deploy/ingress-nginx-controller -- sh -c \
    "curl -fsS -m 5 http://login.$NAMESPACE:4180/ping &&
      { curl -s -m 5 http://canvas.$NAMESPACE:8000/; code=\$?; [ \$code = 7 ] || [ \$code = 28 ]; } &&
      { curl -s -m 5 http://sandbox.$NAMESPACE:8101/; code=\$?; [ \$code = 7 ] || [ \$code = 28 ]; }"
}

# After a first install, the certificate can need a few minutes
for _ in {1..18}; do
  curl -s -o /dev/null -m 10 "https://$ui_host/" && break
  sleep 10
done

check "certificate is valid" curl -sS -o /dev/null -m 15 "https://$ui_host/"
for path in / /api/settings /api/automation/v1 /vscode/ /sockets; do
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
check "other pods cannot reach OpenHands or a sandbox" others_cannot_reach_openhands

check "agent has a GitHub token" in_pod canvas "test -s /run/harness/github-token"
check "agent has its own Docker" in_pod canvas "docker info"
check "agent cannot see the GitHub App's key" in_pod canvas "! ls /etc/harness"
check "agent cannot see the Notion settings" in_pod canvas \
  "! test -e /etc/notion && ! test -e /var/lib/notion-station"
check "agent has no Kubernetes login" in_pod canvas "! ls /var/run/secrets/kubernetes.io"
check "agent cannot become root" in_pod canvas "! sudo -n true"
check "root in the pod is not root on the node" in_pod docker \
  "test \$(id -u) != 0 && ! grep -qE '^ *0 +0 ' /proc/self/uid_map"
check "agent's Docker cannot change the node" as_docker_root \
  "! ( : >> /proc/sys/kernel/panic ) 2> /dev/null"
for address in "$ROUTER" "$NODE_SSH" "$API_ON_LAN" "$API_IN_CLUSTER"; do
  check "agent cannot reach $address" is_blocked "$address"
done

[[ $failures -eq 0 ]] || { echo "$failures failed"; exit 1; }
