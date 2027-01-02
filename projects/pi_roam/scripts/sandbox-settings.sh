#!/bin/bash
# Prints the number of sandboxes, and the memory in GB and CPUs of each: "2 4 4".
# The owner changes them in Pi Roam, which saves them on the cluster. Until then they
# are the ones in infra/app/sandbox-defaults. Fails if it can't tell, because a
# wrong number would remove sandboxes.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source ../raspberry_kube/scripts/target.sh
settings=$(kubectl get configmap sandbox-settings -n pi-roam --ignore-not-found \
  -o jsonpath='{.metadata.name} {.data.number} {.data.memoryGb} {.data.cpus}')
# A name, so that settings without values don't look like none
if [[ -z "$settings" ]]; then
  settings=$(< infra/app/sandbox-defaults)
else
  settings=${settings#sandbox-settings }
fi
if [[ ! "$settings" =~ ^[1-5]\ [2-8]\ [1-6]$ ]]; then
  echo "The sandboxes' settings are wrong: $settings" >&2
  exit 1
fi
echo "$settings"
