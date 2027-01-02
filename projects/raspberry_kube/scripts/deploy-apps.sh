#!/bin/bash
# Installs OpenHands and Pi Roam on the new cluster, and lets their agents use it.
# GitHub deploys the other apps.
set -euo pipefail

cd "$(dirname "$0")/.."
export TARGET=home # This is only for home's new cluster
# Never the usual login, which belongs to the cluster that is running
export KUBECONFIG=${CLUSTER_LOGIN:-$HOME/.kube/new-cluster.yaml}
if [[ ! -s $KUBECONFIG || -z $(kubectl get configmap -n kube-system platform --ignore-not-found -o name) ]]; then
  echo "This needs a new cluster with its platform. Run make platform-apply first." >&2
  exit 1
fi
./scripts/check-secrets.sh

image=$(sed -n 's/^PI_ROAM_IMAGE=//p' targets/home/target.env):$(sed -n 's/^VERSION := //p' ../pi_roam/Makefile)
digest=$(docker buildx imagetools inspect "$image" --format '{{json .Manifest}}' |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["digest"])')
../openhands/scripts/k3s-deploy.sh
IMAGE_DIGEST=$digest ../pi_roam/scripts/deploy.sh
./scripts/agent-access-on.sh
echo "Done. What is left needs you: step 9 in docs/rebuild.md."
