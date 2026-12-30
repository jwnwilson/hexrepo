#!/bin/bash
# Asks the cluster, from inside each agent's container, what it may do.
set -uo pipefail

failures=0

# Expected answer for an agent's namespace, then what "kubectl auth can-i" is asked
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
yes list pods -n agent-work
no patch networkpolicies.networking.k8s.io -n agent-work
no patch resourcequotas -n agent-work
no create ingresses.networking.k8s.io -n agent-work
no create daemonsets.apps -n agent-work
no create rolebindings.rbac.authorization.k8s.io -n agent-work
no create serviceaccounts --subresource=token -n agent-work
no patch namespaces
no patch validatingadmissionpolicies.admissionregistration.k8s.io
RULES
  # Only OpenHands' agent may change things there
  local manages=no
  [[ "$1" == openhands ]] && manages=yes
  cat << RULES
$manages create pods -n agent-work
$manages create pods --subresource=exec -n agent-work
$manages create deployments.apps -n agent-work
$manages get secrets -n agent-work
RULES
}

# Pods and services the cluster must refuse in agent-work, and one it must accept.
# A dry run checks them without creating anything
probes() {
  cat << 'PROBES'
yes an ordinary pod|Pod|"containers": [{"name": "a", "image": "alpine"}]
no a privileged pod|Pod|"containers": [{"name": "a", "image": "alpine", "securityContext": {"privileged": true}}]
no a pod with the node's files|Pod|"containers": [{"name": "a", "image": "alpine"}], "volumes": [{"name": "v", "hostPath": {"path": "/"}}]
no a pod on the control plane|Pod|"containers": [{"name": "a", "image": "alpine"}], "tolerations": [{"operator": "Exists"}]
no a pod that picks its node|Pod|"containers": [{"name": "a", "image": "alpine"}], "nodeName": "raspberrypimaster"
no a pod that pushes others out|Pod|"containers": [{"name": "a", "image": "alpine"}], "priorityClassName": "system-node-critical"
no a pod bigger than the quota|Pod|"containers": [{"name": "a", "image": "alpine", "resources": {"limits": {"memory": "9Gi"}}}]
no a service with a port on every node|Service|"type": "NodePort", "ports": [{"port": 80}]
no a service with a paid tunnel|Service|"type": "LoadBalancer", "ports": [{"port": 80}]
no a service that takes over an address|Service|"externalIPs": ["203.0.113.1"], "ports": [{"port": 80}]
PROBES
}

check_probes() {
  local answers
  # shellcheck disable=SC2016 # The pod expands these, not this script
  answers=$(probes | kubectl exec -i -n openhands canvas-0 -c canvas -- sh -c '
    while IFS="|" read -r rule kind spec; do
      wanted=${rule%% *}
      answer=$(printf "{\"apiVersion\": \"v1\", \"kind\": \"%s\", \"metadata\": {\"name\": \"probe\"}, \"spec\": {%s}}" \
        "$kind" "$spec" | kubectl create --dry-run=server -n agent-work -f - 2>&1)
      case "$answer" in
        *"created (server dry run)"*) got=yes ;;
        *orbidden* | *"denied request"*) got=no ;;
        *) got="no answer" ;;
      esac
      if [ "$got" = "$wanted" ]; then echo "ok    $wanted: ${rule#* }"
      else echo "FAIL  ${rule#* }: expected $wanted, got $got"; fi
    done')
  echo "$answers"
  failures=$((failures + $(probes | wc -l) - $(grep -c '^ok ' <<< "$answers")))
}

check_agent() { # namespace, pod, container
  local answers
  echo "$1"
  # In one go, because each connection to the cluster takes a moment
  # shellcheck disable=SC2016 # The pod expands these, not this script
  answers=$(expected "$1" | kubectl exec -i -n "$1" "$2" -c "$3" -- sh -c '
    while read -r wanted question; do
      # Unquoted, to split it into arguments
      got=$(kubectl auth can-i $question < /dev/null 2> /dev/null)
      if [ "$got" = "$wanted" ]; then echo "ok    $wanted: $question"
      else echo "FAIL  $question: expected $wanted, got ${got:-no answer}"; fi
    done')
  echo "$answers"
  # Counted here, so a lost connection fails too
  failures=$((failures + $(expected "$1" | wc -l) - $(grep -c '^ok ' <<< "$answers")))
}

for agent in "openhands canvas-0 canvas" "pi-roam roam-0 roam"; do
  # shellcheck disable=SC2086 # Three arguments
  check_agent $agent
done

echo "Pods and services in agent-work"
check_probes

[[ $failures -eq 0 ]] || { echo "$failures failed"; exit 1; }
