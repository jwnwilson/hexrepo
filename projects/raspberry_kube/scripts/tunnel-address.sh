#!/bin/bash
# Prints the public address DNS should point at. Every command that changes DNS
# uses this.
set -euo pipefail

ready=$(kubectl get deployment -n frp frpc -o jsonpath='{.status.readyReplicas}')
if [[ $ready != 1 ]]; then
  echo "The tunnel isn't connected. Run make tunnel-status in raspberry_kube." >&2
  exit 1
fi

address=$(kubectl get configmap -n frp frp-server -o jsonpath='{.data.address}')
[[ -n $address ]] || { echo "The tunnel has no address." >&2; exit 1; }
echo "$address"
