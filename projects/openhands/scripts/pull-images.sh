#!/bin/bash
# Downloads the images of the pods that run on desktop-worker-01, while the old
# version still runs. Otherwise the app is down during the download.
#   pull-images.sh <namespace> <file with the manifests>
set -euo pipefail

NODE=desktop-worker-01
POD=download-images
TIMEOUT=10m # The biggest image is about 2 GB

namespace=$1
manifests=$2

# kubectl kustomize puts each setting on a line of its own
images=$(awk -v node="kubernetes.io/hostname: $NODE" '
  function show() { if (here) printf "%s", found; here = 0; found = "" }
  /^---$/ { show(); next }
  index($0, node) { here = 1 }
  /^ *(- )?image: / { found = found $NF "\n" }
  END { show() }
' "$manifests" | sort -u)
if [[ -z "$images" ]]; then
  echo "Found no images for $NODE in $manifests." >&2
  exit 1
fi

remove() { kubectl delete -n "$namespace" "pod/$POD" --ignore-not-found --grace-period=1 > /dev/null; }

# Does nothing but start once from each image, which makes the node download it
print_pod() {
  cat <<POD
apiVersion: v1
kind: Pod
metadata:
  name: $POD
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  enableServiceLinks: false
  nodeSelector:
    kubernetes.io/hostname: $NODE
  tolerations:
    - {key: arch, operator: Equal, value: amd64, effect: NoSchedule}
  containers:
POD
  local number=0 image
  while read -r image; do
    number=$((number + 1))
    cat <<CONTAINER
    - name: image-$number
      image: $image
      command: ["true"]
      securityContext:
        runAsUser: 65532
        runAsGroup: 65532
        readOnlyRootFilesystem: true
        allowPrivilegeEscalation: false
        capabilities: {drop: [ALL]}
        seccompProfile: {type: RuntimeDefault}
      resources:
        requests: {cpu: 10m, memory: 16Mi}
        limits: {cpu: 100m, memory: 32Mi}
CONTAINER
  done <<< "$images"
}

echo "Downloading the images. The running version isn't touched yet."
remove # One that an interrupted deploy left
trap remove EXIT
kubectl create -n "$namespace" -f - <<< "$(print_pod)" > /dev/null
if ! kubectl wait -n "$namespace" "pod/$POD" --for=jsonpath='{.status.phase}'=Succeeded \
  --timeout="$TIMEOUT" > /dev/null; then
  # GitHub's log is public, and an error can name a server of the home network
  kubectl get events -n "$namespace" --field-selector "involvedObject.name=$POD" |
    sed -E 's/[0-9]+(\.[0-9]+){3}|([0-9a-fA-F]{0,4}:){3,}[0-9a-fA-F]*/<address>/g' >&2 || true
  echo "The images could not be downloaded. Nothing was changed, settings and who has access included." >&2
  exit 1
fi
