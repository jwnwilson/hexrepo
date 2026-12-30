#!/bin/bash
# Fails if the agent in a namespace could take over the cluster. Deploys run this
# first, because they open the agent's path to the Kubernetes API.
#
# Usage: check-agent-permissions.sh <namespace>
set -euo pipefail

namespace=$1

# Only asks. "kubectl auth can-i --as" would be shorter, but Rancher refuses it
may() { # verb, resource, API group
  kubectl create -f - -o jsonpath='{.status.allowed}' << EOF
apiVersion: authorization.k8s.io/v1
kind: SubjectAccessReview
spec:
  user: system:serviceaccount:$namespace:agent
  groups: ["system:serviceaccounts", "system:serviceaccounts:$namespace", "system:authenticated"]
  resourceAttributes: {verb: "$1", resource: "$2", group: "$3"}
EOF
}

for question in "get secrets" "create pods" "create clusterrolebindings rbac.authorization.k8s.io"; do
  read -r verb resource group <<< "$question"
  answer=$(may "$verb" "$resource" "$group")
  if [[ "$answer" != false ]]; then
    echo "The agent's permissions are too wide: it may \"$verb $resource\" in every" \
      "namespace (answer: ${answer:-none}). Look for the cause with" \
      "'kubectl get clusterrolebindings -o wide'. Nothing was changed." >&2
    exit 1
  fi
done
