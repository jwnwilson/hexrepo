#!/bin/bash
# Fills in the manifests and applies them. The app's secrets must be up to date first.
#
#   deploy.sh <registry> <version>             apply
#   deploy.sh <registry> <version> --render    only print what it would apply
set -euo pipefail

cd "$(dirname "$0")/../infra/k3s/app"
REGISTRY="${1:?Usage: deploy.sh <registry> <version> [--render]}"
VERSION="${2:?Usage: deploy.sh <registry> <version> [--render]}"

secret_version() {
  kubectl get secret "$1" -o jsonpath='{.metadata.resourceVersion}'
}
ui_secret="$(secret_version temporal-ui-auth)"
secrets="$(secret_version llm-api-secrets)-$(secret_version llm-api-db-secret)"

render() {
  sed -e "s|<ECR_PROXY_IMAGE>|$REGISTRY/llm-api-proxy:$VERSION|g" \
    -e "s|<ECR_INFERENCE_IMAGE>|$REGISTRY/llm-api-inference:$VERSION|g" \
    -e "s|<ECR_TRAINING_IMAGE>|$REGISTRY/llm-api-training:$VERSION|g" \
    -e "s|<ECR_EXPORT_IMAGE>|$REGISTRY/llm-api-export:$VERSION|g" \
    -e "s|<ECR_RUNPOD_IMAGE>|public.ecr.aws/s9x4e5x1/llm-api-runpod:$VERSION|g" \
    -e "s|<TEMPORAL_UI_IMAGE>|$REGISTRY/llm-api-temporal-ui:latest|g" \
    -e "s|<UI_SECRET_VERSION>|$ui_secret|g" \
    -e "s|<SECRET_VERSION>|$secrets|g" "$1"
}

files=()
while IFS= read -r file; do
  files+=("$file")
done < <(find . -name '*.yaml' ! -name '*.example.yaml' ! -name '*.secret.yaml' | sort)

if [[ "${3:-}" == --render ]]; then
  for file in "${files[@]}"; do
    echo "---"
    render "$file"
  done
  exit
fi

# A new cluster can't download private images until this job has run, and by itself
# it only runs every six hours
if [[ -z $(kubectl get secret ecr-credentials --ignore-not-found -o name) ]]; then
  kubectl apply -f llm-api/ecr-cred-refresh.yaml
  kubectl delete job ecr-cred-first --ignore-not-found
  kubectl create job ecr-cred-first --from=cronjob/ecr-cred-refresh
  kubectl wait job/ecr-cred-first --for=condition=Complete --timeout=5m
fi

# The database first: the app's migrations need it when they start
kubectl apply -f llm-api/postgres.yaml
kubectl rollout status statefulset/llm-api-db --timeout=120s
for file in "${files[@]}"; do
  render "$file" | kubectl apply -f -
done
kubectl rollout status deployment/llm-api --timeout=600s
kubectl rollout status deployment/temporal-worker --timeout=600s
