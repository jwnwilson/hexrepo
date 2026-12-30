#!/bin/bash
# Shows what would change, asks, then gives the agents their access.
set -euo pipefail

cd "$(dirname "$0")/.."
ACCESS=infra/agent-access

existing=$(kubectl get namespace agent-work --ignore-not-found -o name)
if [[ -n "$existing" ]]; then
  for folder in "$ACCESS/limits" "$ACCESS"; do
    # 1 means that there are differences
    kubectl diff -k "$folder" || { [ $? -eq 1 ] || exit 1; }
  done
else
  echo "This is the first time. It creates the namespace agent-work, its limits, and:"
  kubectl kustomize "$ACCESS" | grep -E '^(kind|  name|  namespace):'
fi
read -r -p "Type yes to apply this: " answer
# Not just [[ ]]: the bash on macOS wouldn't stop there
if [[ "$answer" != yes ]]; then
  echo "Nothing was changed." >&2
  exit 1
fi

# The limits first: if they fail, the agent gets nothing
kubectl apply -k "$ACCESS/limits"
kubectl apply -k "$ACCESS"
