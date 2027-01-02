#!/bin/bash
# Stops a deploy that the sandboxes aren't ready for. Changes nothing.
# Usage: check-sandboxes.sh <file with the manifests> <number of sandboxes>
set -euo pipefail

# shellcheck source=/dev/null
source "$(dirname "$0")/../../raspberry_kube/scripts/target.sh"

PREVIEWS=5
OTHER_MEMORY=3670016 # KiB, 3.5 GB: what the node used when idle, without sandboxes
KIB_PER_GB=1048576

manifests=${1:?Name the file with the manifests}
wanted=${2:?Give the number of sandboxes}

# Asks outside the home network, where Let's Encrypt looks too
check_dns() {
  local host hosts answer missing=""
  hosts=$(sed -n 's/^  - host: \(sandbox-pi-.*\)$/\1/p' "$manifests")
  if [[ $(grep -c . <<< "$hosts") -ne $PREVIEWS ]]; then
    echo "The manifests don't have an address for each of the $PREVIEWS previews." >&2
    exit 1
  fi
  for host in $hosts; do
    if ! answer=$(dig +short @1.1.1.1 "$host" A); then
      echo "Couldn't look up $host. Nothing was changed. Try again." >&2
      exit 1
    fi
    grep -qE '^[0-9]+(\.[0-9]+){3}$' <<< "$answer" || missing+=" $host"
  done
  [[ -z "$missing" ]] && return
  echo "These addresses have no DNS record:$missing" >&2
  echo "Run 'make apply' first, or add them yourself. Nothing was changed." >&2
  exit 1
}

# What the containers of one sandbox may use together, in KiB
sandbox_memory() {
  # shellcheck disable=SC2016 # These are awk's variables
  awk '
    /^---/ { kind = name = part = "" }
    /^kind: / { kind = $2 }
    /^  name: / { name = $2 }
    /^      [a-zA-Z]+:/ { part = $1 }
    /^          [a-z]+:/ { list = $1 }
    kind == "StatefulSet" && name == "sandbox" && part == "containers:" &&
      list == "limits:" && $1 == "memory:" {
        if ($2 ~ /^[0-9]+Gi$/) sum += $2 * 1048576
        else if ($2 ~ /^[0-9]+Mi$/) sum += $2 * 1024
        else exit 1
      }
    END { if (!sum) exit 1; print sum }
  ' "$manifests"
}

# Only warns: they rarely use all of it at once
check_memory() {
  local each has needs
  each=$(sandbox_memory) || { echo "Can't read the sandboxes' memory limits." >&2; exit 1; }
  has=$(kubectl get node "$AGENT_NODE" -o jsonpath='{.status.allocatable.memory}')
  if [[ ! "$has" =~ ^[0-9]+Ki$ ]]; then
    echo "Warning: can't tell how much memory $AGENT_NODE has, so it may not be enough." >&2
    return
  fi
  needs=$((wanted * each + OTHER_MEMORY))
  [[ $needs -gt ${has%Ki} ]] || return 0
  echo "Warning: $AGENT_NODE may run out of memory, and Linux then stops a program." \
    "With everything else, $wanted sandboxes may use $((needs / KIB_PER_GB)) GB," \
    "and it has $((${has%Ki} / KIB_PER_GB)) GB." >&2
}

check_dns
check_memory
