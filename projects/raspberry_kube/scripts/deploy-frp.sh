#!/bin/bash
# Copies the tunnel's credentials from its server to the cluster, then installs
# or updates the client. Changes no DNS. Visitors stay on the same ingress controller
# unless INGRESS is ingress-nginx or traefik.
set -euo pipefail

NAMESPACE=frp
server=${1:?Give the address of the server}

cd "$(dirname "$0")/.."
credentials=$(mktemp -d)
trap 'rm -rf "$credentials"' EXIT

current=$(kubectl get configmap -n "$NAMESPACE" frp-server --ignore-not-found \
  -o jsonpath='{.data.controller}')
current=${current:-ingress-nginx}
controller=${INGRESS:-$current}
case "$controller" in
  ingress-nginx) service=ingress-nginx-controller.default ;;
  traefik) service=traefik.traefik ;;
  *) echo "INGRESS must be ingress-nginx or traefik." >&2; exit 1 ;;
esac
if ! kubectl get service -n "${service#*.}" "${service%.*}" > /dev/null; then
  echo "kubectl can't find $service, where the tunnel would send traffic." >&2
  exit 1
fi
if [[ $controller == traefik ]]; then
  ready=$(kubectl get deployment -n traefik traefik -o jsonpath='{.status.readyReplicas}')
  [[ -n $ready ]] || { echo "Traefik isn't running. Run make traefik-deploy first." >&2; exit 1; }
fi

# kubectl normally goes through this tunnel. If a switch failed, it couldn't undo it.
uses_home_network() {
  kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}' | python3 -c '
import ipaddress, socket, sys, urllib.parse
host = urllib.parse.urlsplit(sys.stdin.read().strip()).hostname
sys.exit(not ipaddress.ip_address(socket.gethostbyname(host)).is_private)'
}
if [[ $controller != "$current" ]] && ! uses_home_network; then
  echo "kubectl reaches the cluster through the tunnel, so you couldn't go back if this" >&2
  echo "failed. Send it over the home network first: see Change the controller in README.md." >&2
  exit 1
fi
proxy_protocol=$(kubectl get configmap -n default ingress-nginx-controller --ignore-not-found \
  -o jsonpath='{.data.use-proxy-protocol}')
sends=$(grep -q '^transport.proxyProtocolVersion' infra/frp/app/frpc.toml && echo true || true)
[[ $controller == ingress-nginx ]] || proxy_protocol=false # Our Traefik doesn't accept it
if [[ ${proxy_protocol/false/} != "$sends" ]]; then
  echo "Only one of $controller (use-proxy-protocol) and infra/frp/app/frpc.toml" >&2
  echo "(transport.proxyProtocolVersion) uses PROXY protocol. Every site would fail." >&2
  exit 1
fi

for file in token server.crt; do
  # shellcheck disable=SC2029 # The name is meant to expand here
  ssh "root@$server" "cat /etc/frp/$file" > "$credentials/$file"
  [[ -s "$credentials/$file" ]] || { echo "The server has no $file." >&2; exit 1; }
done
version=$({ echo "$server $controller"; cat "$credentials"/*; } | shasum -a 256 | cut -d ' ' -f 1)

kubectl apply -f infra/frp/app/namespace.yaml
kubectl create secret generic frp-credentials -n "$NAMESPACE" --from-file="$credentials" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl create configmap frp-server -n "$NAMESPACE" --from-literal=address="$server" \
  --from-literal=controller="$controller" --from-literal=ingress="$service.svc.cluster.local" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl kustomize infra/frp/app | sed "s/SET_BY_DEPLOY/$version/" | kubectl apply -f -

# Restarting the tunnel also cuts off kubectl, unless it uses the home network
is_ready() { kubectl rollout status -n "$NAMESPACE" deployment/frpc --timeout=20s 2> /dev/null; }
for _ in {1..9}; do is_ready && break; sleep 2; done
if ! is_ready; then
  kubectl logs -n "$NAMESPACE" deployment/frpc --tail=20 >&2
  exit 1
fi
echo "Connected, and sends visitors to $controller. If this is a new server, test a site"
echo "through it before you change DNS: see README.md."
