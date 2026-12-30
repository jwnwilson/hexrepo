#!/bin/bash
# Asks the cluster, from inside each agent's container, what it may do.
set -uo pipefail

failures=0

# Expected answer, then what "kubectl auth can-i" is asked
expected() {
  cat << 'RULES'
yes list nodes
yes get nodes.metrics.k8s.io
yes list pods -n default
yes get pods --subresource=log -n default
yes list events -n kube-system
yes list deployments.apps -n cert-manager
yes list pods -n openhands
no get secrets -n default
no list secrets -n kube-system
no list secrets -n openhands
no list pods -n pi-roam
no get pods --subresource=log -n pi-roam
no list pods -n cattle-system
no create pods -n default
no create pods --subresource=exec -n default
no create pods --subresource=exec -n openhands
no patch deployments.apps -n default
no patch deployments.apps --subresource=scale -n default
no delete persistentvolumeclaims -n default
no patch networkpolicies.networking.k8s.io -n openhands
no patch statefulsets.apps -n openhands
no create rolebindings.rbac.authorization.k8s.io -n default
no create clusterrolebindings.rbac.authorization.k8s.io
no create serviceaccounts --subresource=token -n kube-system
no impersonate users
no get nodes --subresource=proxy
no patch nodes
no get pods --subresource=proxy -n default
no get services --subresource=proxy -n default
RULES
}

check_agent() { # namespace, pod, container
  local answers
  echo "$1"
  # In one go, because each connection to the cluster takes a moment
  # shellcheck disable=SC2016 # The pod expands these, not this script
  answers=$(expected | kubectl exec -i -n "$1" "$2" -c "$3" -- sh -c '
    while read -r wanted question; do
      # Unquoted, to split it into arguments
      got=$(kubectl auth can-i $question < /dev/null 2> /dev/null)
      if [ "$got" = "$wanted" ]; then echo "ok    $wanted: $question"
      else echo "FAIL  $question: expected $wanted, got ${got:-no answer}"; fi
    done')
  echo "$answers"
  # Counted here, so a lost connection fails too
  failures=$((failures + $(expected | wc -l) - $(grep -c '^ok ' <<< "$answers")))
}

for agent in "openhands canvas-0 canvas" "pi-roam roam-0 roam"; do
  # shellcheck disable=SC2086 # Three arguments
  check_agent $agent
done

[[ $failures -eq 0 ]] || { echo "$failures failed"; exit 1; }
