#!/bin/bash
# Copies the tunnel's credentials from its server to the cluster, then installs
# or updates the client. Changes no DNS, and leaves inlets running.
set -euo pipefail

NAMESPACE=frp
server=${1:?Give the address of the server}

cd "$(dirname "$0")/.."
credentials=$(mktemp -d)
trap 'rm -rf "$credentials"' EXIT

if ! kubectl get service -n default ingress-nginx-controller > /dev/null; then
  echo "kubectl can't find ingress-nginx-controller in default, where the tunnel sends traffic." >&2
  exit 1
fi
proxy_protocol=$(kubectl get configmap -n default ingress-nginx-controller --ignore-not-found \
  -o jsonpath='{.data.use-proxy-protocol}')
sends=$(grep -q '^transport.proxyProtocolVersion' infra/frp/app/frpc.toml && echo true || true)
if [[ ${proxy_protocol/false/} != "$sends" ]]; then
  echo "Only one of ingress-nginx (use-proxy-protocol) and infra/frp/app/frpc.toml" >&2
  echo "(transport.proxyProtocolVersion) uses PROXY protocol. Every site would fail." >&2
  exit 1
fi

for file in token server.crt; do
  # shellcheck disable=SC2029 # The name is meant to expand here
  ssh "root@$server" "cat /etc/frp/$file" > "$credentials/$file"
  [[ -s "$credentials/$file" ]] || { echo "The server has no $file." >&2; exit 1; }
done
version=$({ echo "$server"; cat "$credentials"/*; } | shasum -a 256 | cut -d ' ' -f 1)

kubectl apply -f infra/frp/app/namespace.yaml
kubectl create secret generic frp-credentials -n "$NAMESPACE" --from-file="$credentials" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl create configmap frp-server -n "$NAMESPACE" --from-literal=address="$server" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl kustomize infra/frp/app | sed "s/SET_BY_DEPLOY/$version/" | kubectl apply -f -

if ! kubectl rollout status -n "$NAMESPACE" deployment/frpc --timeout=3m; then
  kubectl logs -n "$NAMESPACE" deployment/frpc --tail=20 >&2
  exit 1
fi
echo "Connected. Test a site through it before you change DNS: see README.md."
