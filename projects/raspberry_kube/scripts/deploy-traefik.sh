#!/bin/bash
# Installs or updates Traefik beside ingress-nginx. Visitors keep using whichever
# one the tunnel points at: see INGRESS in deploy-frp.sh.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
kubernetes_api=$(../openhands/scripts/kubernetes-api-address.sh)

kubectl kustomize "infra/traefik/$ENTRY" | sed "s/KUBERNETES_API/$kubernetes_api/" | kubectl apply -f -
if ! kubectl rollout status -n traefik deployment/traefik --timeout=3m; then
  kubectl logs -n traefik deployment/traefik --tail=20 >&2
  exit 1
fi
echo "Traefik is running."
# A new cluster doesn't have ingress-nginx
if [[ -n $(kubectl get deployment -n default ingress-nginx-controller --ignore-not-found -o name) ]]; then
  echo "Compare it with ingress-nginx: make traefik-check"
fi
