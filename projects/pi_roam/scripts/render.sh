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

# Prints a manifest of preview.yaml once for each sandbox, and any other as it is.
# Labels need the quotes that kustomize drops, or they would be numbers.
# shellcheck disable=SC2016 # These are awk's variables
repeat_previews='
  BEGIN { RS = "\n---\n" }
  { sub(/\n+$/, "") }
  !/preview-NUMBER/ { show($0); next }
  {
    for (i = 1; i <= count; i++) {
      one = $0
      gsub(/: NUMBER/, ": \"" i "\"", one)
      gsub(/NUMBER/, i, one)
      gsub(/INDEX/, i - 1, one)
      show(one)
    }
  }
  function show(manifest) { printf "%s%s\n", separator, manifest; separator = "---\n" }
'
kubectl kustomize --load-restrictor LoadRestrictionsNone "$app" |
  sed "s/SANDBOX_COUNT/$number/" |
  awk -v count="$number" "$repeat_previews"
