#!/bin/bash
# Changes our plugin and the task rules while Pi Roam runs. Nothing restarts, and agents
# carry on. scripts/deploy.sh runs both steps:
#   update-code.sh send <folder>  Puts them on the cluster, and the old ones in the folder
#   update-code.sh load <folder>  Waits until the pod has them, then loads the plugin. If
#                                 that fails, it brings back the old ones
#   update-code.sh undo <folder>  Only puts the old ones back, when Pi Roam doesn't start
#   update-code.sh reload <folder>  Waits until the pod has those, then loads them
set -euo pipefail

NAMESPACE=pi-roam
PLUGIN=hexrepo.agent-tasks
TRIES=60 # With 5 seconds between them. Kubernetes takes a minute or two
# Config maps, and their folders in the pod in the same order. As in infra/app/roam.yaml
MAPS=(agent-tasks rules-adaptor rules-domain rules-interactor)
RULES=/opt/harness-helper/src/harness_helper
FOLDERS=(/opt/pi-plugins/agent-tasks/src "$RULES/adaptor" "$RULES/domain" "$RULES/interactor")

step=${1:-}
staging=${2:?Name a folder for the old version}
old=$staging/old-code.json
cd "$(dirname "$0")/.."

saved() { kubectl get configmap "${MAPS[@]}" -n "$NAMESPACE" --ignore-not-found -o json; }
# On the server, because the ordinary way has a limit of 256 KB
put() { kubectl apply --server-side --force-conflicts -n "$NAMESPACE" -f "$1" > /dev/null; }

send() {
  # Without what only the cluster may set
  saved | jq -n '{apiVersion: "v1", kind: "List", items: [inputs | .items[] |
    {apiVersion, kind, metadata: {name: .metadata.name}, data}]}' > "$old"
  kubectl kustomize --load-restrictor LoadRestrictionsNone infra/app/code > "$staging/code.yaml"
  # Some of them can have changed before one is refused
  put "$staging/code.yaml" || { undo; exit 1; }
}

in_pod() { kubectl exec roam-0 -n "$NAMESPACE" -c roam -- "$@"; }
# Each prints one line for all the files, with their names
wanted_files() {
  saved | jq -j '.items | sort_by(.metadata.name)[].data | to_entries | sort_by(.key)[] |
    "\(.key)\n\(.value)\n"' | shasum -a 256 | cut -d ' ' -f 1
}
# shellcheck disable=SC2016 # The pod expands it
FILES_IN_POD='export LC_ALL=C; for folder in "$@"; do
  cd "$folder" || exit 1
  for file in *; do echo "$file"; cat "$file" || exit 1; echo; done
done | sha256sum | cut -d " " -f 1'

wait_for_files() {
  local wanted found
  wanted=$(wanted_files) || return 1
  for ((try = 0; try < TRIES; try++)); do
    found=$(in_pod sh -c "$FILES_IN_POD" sh "${FOLDERS[@]}") || found=""
    [[ "$found" != "$wanted" ]] || return 0
    sleep 5
  done
  echo "The pod didn't get the new files." >&2
  return 1
}

# `pi-roam apply` says that it worked even when the plugin didn't load, and then the old
# one runs on. Only the list tells: "changed" or "failed" instead of only "required"
load_plugin() {
  local line
  # Not shown, because this log is public. `pi-roam plugin list` has the reason
  in_pod pi-roam apply > /dev/null 2>&1 || { echo "Pi Roam couldn't load the new code." >&2; return 1; }
  line=$(in_pod pi-roam plugin list | grep -F " $PLUGIN ") || return 1
  [[ "$line" =~ $PLUGIN\ +required\ +[0-9.]+\ *$ ]] && return 0
  echo "The plugin didn't load: $line" >&2
  return 1
}

undo() {
  if [[ $(jq '.items | length' "$old") == 0 ]]; then
    echo "There is no earlier version to bring back." >&2
    exit 1
  fi
  echo "Bringing back the old version." >&2
  put "$old"
}

reload() { wait_for_files && load_plugin; }

load() {
  if reload; then
    echo "Pi Roam runs the new plugin and task rules."
    return
  fi
  undo
  if reload; then
    echo "The old version is back, and nothing restarted for it. Fix the new one, then deploy again." >&2
  else
    echo "The old version didn't load either. Look at 'make logs'." >&2
  fi
  exit 1
}

case "$step" in
  send | load | undo | reload) "$step" ;;
  *) echo "Usage: update-code.sh send | load | undo | reload <folder>" >&2; exit 2 ;;
esac
