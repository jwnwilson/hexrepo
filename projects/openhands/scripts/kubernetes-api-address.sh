#!/bin/bash
# Prints the address behind the cluster's API, for the network policies.
set -euo pipefail

address=$(kubectl get endpointslices -n default -l kubernetes.io/service-name=kubernetes \
  -o jsonpath='{.items[*].endpoints[*].addresses[*]}')
# Exactly one, because the policies have room for one
if [[ ! "$address" =~ ^[0-9]+(\.[0-9]+){3}$ ]]; then
  echo "Expected one address for the Kubernetes API, but got: ${address:-none}" >&2
  exit 1
fi
echo "$address"
