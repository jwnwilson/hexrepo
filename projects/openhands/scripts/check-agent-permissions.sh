#!/bin/bash
# Fails if the agent in a namespace could take over the cluster or another app.
# Deploys run this first, because they open the agent's path to the Kubernetes API.
# It asks about the usual ways, so it can't prove that there is no other.
#
# Usage: check-agent-permissions.sh <namespace>
set -euo pipefail

agent=$1

# Verb, resource, API group. None of these may be allowed, anywhere
in_any_namespace() {
  cat << 'RIGHTS'
get secrets
create pods
create pods/exec
create pods/ephemeralcontainers
create serviceaccounts/token
create deployments apps
patch deployments apps
create daemonsets apps
patch daemonsets apps
create statefulsets apps
patch statefulsets apps
create jobs batch
create cronjobs batch
create rolebindings rbac.authorization.k8s.io
RIGHTS
}

cluster_wide() {
  cat << 'RIGHTS'
create clusterrolebindings rbac.authorization.k8s.io
bind clusterroles rbac.authorization.k8s.io
escalate clusterroles rbac.authorization.k8s.io
get nodes/proxy
create nodes/proxy
create persistentvolumes
patch namespaces
impersonate users
impersonate groups
impersonate serviceaccounts
patch validatingadmissionpolicies admissionregistration.k8s.io
create mutatingwebhookconfigurations admissionregistration.k8s.io
RIGHTS
}

question() { # namespace or "", verb, resource, API group
  local name=${3%%/*} subresource=""
  [[ "$3" == */* ]] && subresource=${3#*/}
  cat << EOF
---
apiVersion: authorization.k8s.io/v1
kind: SubjectAccessReview
spec:
  user: system:serviceaccount:$agent:agent
  groups: ["system:serviceaccounts", "system:serviceaccounts:$agent", "system:authenticated"]
  resourceAttributes:
    {namespace: "$1", verb: "$2", resource: "$name", subresource: "$subresource", group: "$4"}
EOF
}

questions() {
  local verb resource group namespace
  while read -r verb resource group; do
    question "" "$verb" "$resource" "$group"
  done < <(cluster_wide)
  # An empty namespace asks about all of them at once
  for namespace in "" default kube-system cert-manager openhands pi-roam cattle-system; do
    while read -r verb resource group; do
      question "$namespace" "$verb" "$resource" "$group"
    done < <(in_any_namespace)
  done
}

asked=$(questions)
# Only asks. "kubectl auth can-i --as" would be shorter, but Rancher refuses it
answers=$(kubectl create -f - -o jsonpath='{.status.allowed} {.spec.resourceAttributes}{"\n"}' <<< "$asked")
allowed=$(grep -v '^false ' <<< "$answers" || true)
if [[ -n "$allowed" ]]; then
  echo "The agent's permissions are too wide. It may:" >&2
  head -5 <<< "${allowed//true /  }" >&2
  echo "Look for the cause with 'kubectl get clusterrolebindings,rolebindings -A -o wide'." \
    "Nothing was changed." >&2
  exit 1
fi
if [[ $(wc -l <<< "$answers") -ne $(grep -c '^kind:' <<< "$asked") ]]; then
  echo "The cluster didn't say what the agent's permissions are. Nothing was changed." >&2
  exit 1
fi
