#!/bin/bash
# Prints "no" if a deploy leaves OpenHands' pod, and so its agents, alone. Anything else,
# also an error, means that it may restart. Changes nothing on the cluster.
set -euo pipefail

NAMESPACE=openhands

cd "$(dirname "$0")/.."

# Kubernetes fills in the same defaults in both. Only a difference here starts a new pod
new=$(kubectl kustomize --load-restrictor LoadRestrictionsNone infra/k3s/app |
  kubectl apply --dry-run=server -l app=canvas -f - -o jsonpath='{.spec.template}')
running=$(kubectl get statefulset canvas -n "$NAMESPACE" -o jsonpath='{.spec.template}')
# They differ while an earlier change still has to reach the pod
revisions=$(kubectl get statefulset canvas -n "$NAMESPACE" \
  -o jsonpath='{.status.currentRevision} {.status.updateRevision}')

if [[ -n "$new" && "$new" == "$running" && "$revisions" =~ ^([^ ]+)\ ([^ ]+)$ &&
  "${BASH_REMATCH[1]}" == "${BASH_REMATCH[2]}" ]]; then
  echo no
else
  echo yes
fi
