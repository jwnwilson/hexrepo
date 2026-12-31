#!/bin/bash
# Installs the real platform on an empty two-node cluster in Docker, and checks it.
# Touches no real cluster. Needs about 6 GB of memory and 12 minutes.
set -euo pipefail

cd "$(dirname "$0")/.."
name=platform-check-$$
work=$(mktemp -d)
image=rancher/k3s:$(sed -n 's/^k3s_version: \(.*\)+\(.*\)/\1-\2/p' infra/nodes/group_vars/cluster.yaml)
export CLUSTER_LOGIN=$work/login.yaml KUBECONFIG=$work/login.yaml
# Test certificates, and no email address
export ACME_SERVER=https://acme-staging-v02.api.letsencrypt.org/directory ACME_EMAIL=

cleanup() {
  docker rm -fv "$name-master" "$name-worker" > /dev/null 2>&1 || true
  docker network rm "$name" > /dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

report() { # description, command...
  if "${@:2}" > "$work/log" 2>&1; then echo "ok    $1"; else
    echo "FAIL  $1" >&2
    tail -30 "$work/log" >&2
    kubectl get pods -A 2> /dev/null | grep -vE 'Running|Completed' >&2 || true
    exit 1
  fi
}
retry() { # seconds, command...
  local end=$((SECONDS + $1))
  until "${@:2}"; do ((SECONDS < end)) || return 1; sleep 3; done
}
start() { # node, docker's options, then K3s' after --
  docker run -d --privileged --network "$name" --name "$name-$1" --hostname "$1" \
    --tmpfs /run --tmpfs /var/run -e K3S_TOKEN="$name" "${@:2}" > /dev/null
  # Real machines have this, and monitoring needs it to read their disks
  docker exec "$name-$1" mount --make-rshared /
}

docker network create "$name" > /dev/null
start master -p 127.0.0.1::6443 "$image" server --disable traefik \
  --node-taint node-role.kubernetes.io/control-plane:NoSchedule
start worker -e K3S_URL="https://$name-master:6443" "$image" agent
login() {
  docker exec "$name-master" cat /etc/rancher/k3s/k3s.yaml |
    sed "s/127.0.0.1:6443/$(docker port "$name-master" 6443)/" > "$KUBECONFIG" && kubectl get node worker
}
report "an empty cluster starts" retry 90 login
report "and both nodes are ready" kubectl wait node --all --for=condition=Ready --timeout=90s

# A cluster that has apps already, like the one in use
refuses() { ! ./scripts/deploy-platform.sh && [[ -z $(kubectl get configmap -n kube-system platform --ignore-not-found) ]]; }
kubectl create namespace cattle-system > /dev/null
report "refuses a cluster with apps it didn't install" refuses
kubectl delete namespace cattle-system > /dev/null
kubectl create cronjob app --image app --schedule '0 0 1 1 *' > /dev/null
report "and one with an app in the default namespace" refuses
kubectl delete cronjob app > /dev/null
cat > "$work/kubectl" << FAKE
#!/bin/bash
[[ \$* == "get namespace"* ]] && exit 1
exec $(command -v kubectl) "\$@"
FAKE
chmod +x "$work/kubectl"
cant_look() { PATH="$work:$PATH" refuses; }
report "and one it can't look into" cant_look

report "the platform installs" ./scripts/deploy-platform.sh
# From where the tunnel's client runs, because only that may reach Traefik
kubectl create namespace frp > /dev/null
kubectl run visitor -n frp --labels app=frpc --image curlimages/curl:8.17.0 --command -- sleep 3600 > /dev/null
kubectl wait pod -n frp visitor --for=condition=Ready --timeout=2m > /dev/null
rancher_answers() {
  [[ $(kubectl exec -n frp visitor -- curl -sk -m 10 \
    --connect-to ::traefik.traefik:443 https://rancher.jwnwilson.co.uk/ping) == pong ]]
}
report "a visitor reaches Rancher through Traefik" retry 60 rancher_answers
report "Rancher asks for a certificate" retry 60 kubectl get certificate -n cattle-system tls-rancher-ingress
report "monitoring collects from both nodes" retry 120 sh -c "kubectl exec -n cattle-monitoring-system \
  prometheus-rancher-monitoring-prometheus-0 -c prometheus -- wget -qO- \
  'http://localhost:9090/api/v1/query?query=count(node_uname_info)' | grep -q '\"2\"'"
report "it can run again" ./scripts/deploy-platform.sh
