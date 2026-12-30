#!/bin/bash
# Asks the cluster, from inside each agent's container, what it may do.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1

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
no create persistentvolumeclaims -n agent-work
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

# What the cluster must refuse in agent-work, and why. Each is one change to
# example.yaml. A dry run checks them without creating anything.
# Words in the refusal ("-" if it must be accepted) | what it is | change to the pod's
# or service's spec
probes() {
  cat << 'PROBES'
-|the example pod|pod|{}
-|the example service|service|{}
privileged|a privileged pod|pod|{"containers": [{"name": "a", "image": "a", "securityContext": {"privileged": true, "capabilities": {"drop": ["ALL"]}}}]}
hostPath|a pod with the node's files|pod|{"volumes": [{"name": "v", "hostPath": {"path": "/"}}]}
control plane|a pod on the control plane|pod|{"tolerations": [{"operator": "Exists"}]}
by name|a pod that picks its node|pod|{"nodeName": "raspberrypimaster"}
push other apps|a pod that pushes others out|pod|{"priorityClassName": "system-node-critical"}
exceeded quota|a pod bigger than the quota|pod|{"containers": [{"name": "a", "image": "a", "resources": {"limits": {"memory": "9Gi"}}, "securityContext": {"capabilities": {"drop": ["ALL"]}}}]}
NET_RAW|a pod that can fake its address|pod|{"containers": [{"name": "a", "image": "a"}]}
terminationGracePeriodSeconds|a pod that ends without warning|pod|{"terminationGracePeriodSeconds": 0}
guard|a pod that doesn't wait for the network block|pod|{"initContainers": []}
ClusterIP|a service with a port on every node|service|{"type": "NodePort"}
ClusterIP|a service with a paid tunnel|service|{"type": "LoadBalancer"}
ClusterIP|a service that takes over an address|service|{"externalIPs": ["203.0.113.1"]}
PROBES
}

in_agent() { # Runs a command as OpenHands' agent
  kubectl exec -i -n openhands canvas-0 -c canvas -- "$@"
}

report() { # passed (0 or not), description
  if [[ $1 -eq 0 ]]; then echo "ok    $2"; else
    echo "FAIL  $2"
    failures=$((failures + 1))
  fi
}

# Prints a pod or service made from example.yaml, with some of its spec replaced
example() { # pod or service, name, changes
  kubectl create --dry-run=client -o json -f infra/agent-access/example.yaml |
    jq -s --arg kind "$1" --arg name "$2" --argjson changes "$3" '
      if $kind == "service" then .[] | select(.kind == "Service")
      else .[] | select(.kind == "Deployment") | .spec.template
        + {apiVersion: "v1", kind: "Pod"} end
      | .metadata = {name: $name} | .spec += $changes'
}

check_probes() {
  local reason description kind changes answer
  while IFS='|' read -r reason description kind changes; do
    answer=$(example "$kind" probe "$changes" |
      in_agent kubectl create --dry-run=server -n agent-work -f - 2>&1)
    if [[ "$reason" == - ]]; then
      [[ "$answer" == *"created (server dry run)"* ]]
      report $? "accepted: $description"
    else
      [[ "$answer" == *[Ff]orbidden*"$reason"* || "$answer" == *"denied request"*"$reason"* ]]
      report $? "refused: $description"
    fi
  done < <(probes)
}

# From the first moment of a real pod, because K3s blocks its network a little late
check_network() {
  local pod=access-check-$RANDOM api node changes result
  api=$(kubectl get endpointslices -n default -l kubernetes.io/service-name=kubernetes \
    -o jsonpath='{.items[0].endpoints[0].addresses[0]}')
  node=$(kubectl get pod canvas-0 -n openhands -o jsonpath='{.status.hostIP}')
  # shellcheck disable=SC2016 # The pod expands these, not this script
  changes=$(jq -n --arg api "$api" --arg node "$node" '{restartPolicy: "Never", containers: [{
    name: "check", image: "alpine:3.23",
    securityContext: {capabilities: {drop: ["ALL"]}},
    readinessProbe: {exec: {command: ["test", "-e", "/tmp/done"]}, periodSeconds: 1, failureThreshold: 100},
    command: ["sh", "-c", "for i in 1 2 3; do for to in \"$1 6443\" \"$1 10250\" \"$2 22\" \"10.43.0.1 443\"; do nc -z -w 2 $to && echo reached $to; done; done; nc -z -w 5 1.1.1.1 443 && echo internet; touch /tmp/done; sleep 300", "sh", $api, $node]}]}')
  example pod "$pod" "$changes" | in_agent kubectl create -n agent-work -f - > /dev/null
  in_agent kubectl wait -n agent-work "pod/$pod" --for=condition=Ready --timeout=120s > /dev/null
  result=$(in_agent kubectl logs -n agent-work "$pod" -c check)
  [[ "$(in_agent kubectl delete pod -n agent-work "$pod" --dry-run=server --force 2>&1)" == *"by force"* ]]
  report $? "refused: deleting a running pod by force"
  in_agent kubectl delete pod -n agent-work "$pod" --grace-period=1 --wait=false > /dev/null
  report $? "accepted: deleting a pod"
  [[ "$result" == *internet* ]]
  report $? "a pod in agent-work reaches the internet"
  # Only means something if the pod ran
  [[ "$result" == *internet* && "$result" != *reached* ]]
  report $? "a pod in agent-work never reaches the cluster's API or the nodes"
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
check_network

[[ $failures -eq 0 ]] || { echo "$failures failed"; exit 1; }
