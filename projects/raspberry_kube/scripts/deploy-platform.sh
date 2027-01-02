#!/bin/bash
# Installs or updates what every app needs, on a cluster that nodes-apply made:
# Traefik, cert-manager, Rancher and monitoring. Safe to run again.
# With a tunnel, nothing is public until that connects. Without one, Traefik answers at
# once, and only ADMIN_ADDRESSES may open Rancher.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
# Never the usual login, which belongs to the cluster that is running
export KUBECONFIG=$NEW_LOGIN
[[ -s $KUBECONFIG ]] || { echo "There is no new cluster yet. Run make nodes-apply first." >&2; exit 1; }
# shellcheck disable=SC1091 # A separate file, so shellcheck does not read it
source infra/platform/versions.env
acme_server=https://acme-v02.api.letsencrypt.org/directory
[[ $CERTIFICATES == real ]] || acme_server=https://acme-staging-v02.api.letsencrypt.org/directory
# Home's isn't in its target.env, because this repo is public
[[ $TARGET != home ]] || ACME_EMAIL=$(ENV_FILE=.env.k3s ../openhands/scripts/setting.sh ACME_EMAIL)
if [[ ! $ACME_EMAIL =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+$ && -n $ACME_EMAIL ]]; then
  echo "ACME_EMAIL isn't an email address." >&2
  exit 1
fi

if ! kubectl get node "$AGENT_NODE" > /dev/null; then
  echo "This cluster has no $AGENT_NODE, so it isn't $TARGET_NAME's. Nothing was changed." >&2
  exit 1
fi
# The marker says that this script made what is there
marker=$(kubectl get configmap -n kube-system platform --ignore-not-found -o name)
# On their own lines, so that a failed lookup stops the script
namespaces=$(kubectl get namespace -o name)
others=$(kubectl get deployment,statefulset,daemonset,job,cronjob,pod -n default -o name)
others+=$(grep -vE '/(default|kube-.*)$' <<< "$namespaces" || true)
if [[ -z $marker && -n $others ]]; then
  echo "This cluster already has apps, and this script didn't install them. Nothing was changed." >&2
  exit 1
fi
[[ -n $marker ]] || kubectl create configmap -n kube-system platform

install() { # release, namespace, repository, version, helm's options...
  echo "Installing $1 $4"
  helm upgrade --install "$1" "$1" --namespace "$2" --create-namespace \
    --repo "$3" --version "$4" --wait --timeout 15m "${@:5}" > /dev/null
}

values=$(mktemp -d)
trap 'rm -rf "$values"' EXIT
# Through a tunnel, every visitor has the tunnel's address
allowed=${ADMIN_ADDRESSES// /,}
[[ $ENTRY == direct ]] || allowed=""
for file in rancher monitoring; do
  sed "s/TARGET_DOMAIN/$DOMAIN/; s|ADMIN_ADDRESSES|\"$allowed\"|; s/CERTIFICATE_ISSUER/$CERTIFICATE_ISSUER/" "infra/platform/$file.yaml" > "$values/$file.yaml"
done
[[ -n $allowed ]] || sed -i.bak '/whitelist-source-range/d' "$values/rancher.yaml"

# One server is the control plane too, so nothing could run elsewhere
[[ $ENTRY == tunnel ]] ||
  sed -i.bak '/control-plane, operator: DoesNotExist/d' "$values/monitoring.yaml"

./scripts/deploy-traefik.sh
install cert-manager cert-manager https://charts.jetstack.io "$CERT_MANAGER" \
  --values infra/platform/cert-manager.yaml
sed "s|ACME_SERVER|$acme_server|; s|ACME_EMAIL|$ACME_EMAIL|; s/CERTIFICATE_ISSUER/$CERTIFICATE_ISSUER/" infra/platform/issuer.yaml |
  kubectl apply -f -
install rancher cattle-system https://releases.rancher.com/server-charts/stable "$RANCHER" \
  --values "$values/rancher.yaml"
# Rancher starts this after it says it is ready. It checks every change to a
# namespace, so until it answers, Kubernetes refuses them
webhook_starts() { kubectl rollout status -n cattle-system deployment/rancher-webhook --timeout=20s; }
for _ in {1..30}; do webhook_starts 2> /dev/null && break; sleep 5; done
webhook_starts
if [[ $MONITORING == true ]]; then
  monitoring() { # release
    install "$1" cattle-monitoring-system https://charts.rancher.io "$MONITORING_CHART" \
      --values "$values/monitoring.yaml"
  }
  monitoring rancher-monitoring-crd
  # Kubernetes can take a while to offer the new kinds, and monitoring's chart refuses to
  # install without them
  kinds_missing() {
    local offered kinds
    offered=$(kubectl api-resources --api-group=monitoring.coreos.com -o name) || return 0
    kinds=$(kubectl get crd -o name | sed -n 's|.*/\(.*\.monitoring\.coreos\.com\)$|\1|p') || return 0
    [[ -z $kinds ]] || grep -vxF "$offered" <<< "$kinds" > /dev/null
  }
  for _ in {1..60}; do kinds_missing || break; sleep 5; done
  if kinds_missing; then
    echo "Kubernetes doesn't offer monitoring's new kinds yet. Run this again." >&2
    exit 1
  fi
  monitoring rancher-monitoring
fi
if ! kubectl wait "clusterissuer/$CERTIFICATE_ISSUER" --for=condition=Ready --timeout=2m; then
  echo "Let's Encrypt didn't accept the account. See kubectl describe clusterissuer $CERTIFICATE_ISSUER" >&2
  exit 1
fi
echo "Ready."
[[ $TARGET != home ]] || echo "Next, connect the tunnel: step 6 in docs/rebuild.md."
