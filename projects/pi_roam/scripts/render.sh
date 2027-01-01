#!/bin/bash
# Prints every manifest, for these sandboxes, or the ones in infra/app/sandbox-defaults:
#   render.sh <number> <memory in GB> <CPUs>
# scripts/deploy.sh fills in what is left in capitals.
set -euo pipefail

app=$(dirname "$0")/../infra/app
previews=5 # Always all of them, so that adding a sandbox needs no deploy
settings="$*"
[[ $# -gt 0 ]] || settings=$(< "$app/sandbox-defaults")
if [[ ! "$settings" =~ ^([1-5])\ ([2-8])\ ([1-6])$ ]]; then
  echo "Give 1 to 5 sandboxes, 2 to 8 GB and 1 to 6 CPUs." >&2
  exit 1
fi
number=${BASH_REMATCH[1]} memory=${BASH_REMATCH[2]} cpus=${BASH_REMATCH[3]}

# Prints a manifest of preview.yaml once for each address, and any other as it is.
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
  sed "s/SANDBOX_COUNT/$number/; s/SANDBOX_MEMORY/$memory/; s/SANDBOX_CPUS/\"$cpus\"/" |
  awk -v count="$previews" "$repeat_previews"
