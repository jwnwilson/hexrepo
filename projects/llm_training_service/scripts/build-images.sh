#!/bin/bash
# Builds and pushes every image of the service, tagged with a version and "latest".
# Unchanged images come from the registry's cache, so they take seconds.
#
#   build-images.sh <registry> <version>
set -euo pipefail

cd "$(dirname "$0")/.."
REGISTRY="${1:?Usage: build-images.sh <registry> <version>}"
VERSION="${2:?Usage: build-images.sh <registry> <version>}"
# Public, so that RunPod and Vast.ai can pull it without a login
PUBLIC_IMAGE=public.ecr.aws/s9x4e5x1/llm-api-runpod
# The cluster has Raspberry Pis (arm64) and a desktop (amd64)
CLUSTER_PLATFORMS=linux/amd64,linux/arm64

build() {
  local folder="$1" image="$2" platforms="$3"
  echo "::group::$folder"
  docker buildx build . --file "docker/$folder/Dockerfile" --platform "$platforms" --push \
    --tag "$image:$VERSION" --tag "$image:latest" \
    --cache-from "type=registry,ref=$image:buildcache" \
    --cache-to "type=registry,ref=$image:buildcache,mode=min"
  echo "::endgroup::"
}

for name in proxy inference training export; do
  build "$name" "$REGISTRY/llm-api-$name" "$CLUSTER_PLATFORMS"
done
build remote-training "$PUBLIC_IMAGE" linux/amd64

# The cluster can't pull this one from Docker Hub reliably, so it uses a copy
docker buildx imagetools create --tag "$REGISTRY/llm-api-temporal-ui:latest" temporalio/ui:latest
