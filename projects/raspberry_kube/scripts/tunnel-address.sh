#!/bin/bash
# Prints the public address DNS should point at. Every command that changes DNS
# uses this, so change the default here once every site works through frp.
set -euo pipefail

TUNNEL=${TUNNEL:-inlets}

case "$TUNNEL" in
  inlets)
    address=$(kubectl get tunnel -n default ingress-nginx-controller-tunnel \
      -o jsonpath='{.status.hostIP}')
    ;;
  frp)
    ready=$(kubectl get deployment -n frp frpc -o jsonpath='{.status.readyReplicas}')
    if [[ $ready != 1 ]]; then
      echo "The frp tunnel isn't connected. Run make tunnel-status in raspberry_kube." >&2
      exit 1
    fi
    address=$(kubectl get configmap -n frp frp-server -o jsonpath='{.data.address}')
    ;;
  *)
    echo "TUNNEL must be inlets or frp." >&2
    exit 1
    ;;
esac

[[ -n $address ]] || { echo "The $TUNNEL tunnel has no address." >&2; exit 1; }
echo "$address"
