#!/bin/bash
# Installs the target's agents on a cluster with the platform. At home, that is OpenHands
# and Pi Roam, which may also use the cluster. GitHub deploys the other apps there.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
# Never the usual login, which belongs to the cluster that is running
export KUBECONFIG=$NEW_LOGIN
if [[ ! -s $KUBECONFIG || -z $(kubectl get configmap -n kube-system platform --ignore-not-found -o name) ]]; then
  echo "This needs a new cluster with its platform. Run make platform-apply first." >&2
  exit 1
fi
[[ $TARGET != home ]] || ./scripts/check-secrets.sh

image=$PI_ROAM_IMAGE:$(sed -n 's/^VERSION := //p' ../pi_roam/Makefile)
digest=$(docker buildx imagetools inspect "$image" --format '{{json .Manifest}}' |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["digest"])')
[[ -n $digest ]] || { echo "There is no image $image." >&2; exit 1; }
has_openhands() { [[ " $APPS " == *" openhands "* ]]; }
if has_openhands; then ../openhands/scripts/k3s-deploy.sh; fi
IMAGE_DIGEST=$digest ../pi_roam/scripts/deploy.sh
if has_openhands; then ./scripts/agent-access-on.sh; fi
[[ $TARGET != home ]] || echo "Done. What is left needs you: step 9 in docs/rebuild.md."
