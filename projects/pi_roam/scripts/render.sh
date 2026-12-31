#!/bin/bash
# Prints every manifest, for the number of sandboxes in infra/app/sandbox-count or
# the one given. scripts/deploy.sh fills in what is left in capitals.
set -euo pipefail

app=$(dirname "$0")/../infra/app
number=${1-$(< "$app/sandbox-count")}
if [[ ! "$number" =~ ^[1-5]$ ]]; then
  echo "The number of sandboxes must be 1 to 5." >&2
  exit 1
fi
kubectl kustomize --load-restrictor LoadRestrictionsNone "$app" |
  sed "s/SANDBOX_COUNT/$number/"
