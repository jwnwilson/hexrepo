#!/bin/bash
# Waits until no agent is working, because a deploy restarts them:
#   wait-for-agents.sh <openhands|pi-roam>
set -euo pipefail

CHECKS=120
SECONDS_BETWEEN=30

# Each prints how many agents are working. The pod expands these, not this script
# shellcheck disable=SC2016
case "${1:-}" in
  openhands)
    pod=canvas-0 container=canvas
    count='curl -fsS -m 20 -H "X-Session-API-Key: $LOCAL_BACKEND_API_KEY" \
      "http://127.0.0.1:8000/api/conversations/count?status=running"'
    ;;
  pi-roam)
    # A session in use has its own process, which ends after 5 quiet minutes
    pod=roam-0 container=roam
    count='server=$(pgrep -d , -P 1 -f "pi-roam server") || exit 1
      pgrep -c -P "$server" -f "^(/[^ ]*/)?node " || true'
    ;;
  *) echo "Usage: wait-for-agents.sh <openhands|pi-roam>" >&2; exit 1 ;;
esac

working() { # Prints a number, or something else if it can't tell
  local started
  started=$(kubectl get pod "$pod" -n "$1" --ignore-not-found \
    -o jsonpath="{.status.containerStatuses[?(@.name==\"$container\")].state.running.startedAt}") ||
    return 0
  # An app that isn't running has no agents, and this deploy may be what fixes it
  [[ -n "$started" ]] || { echo 0; return; }
  kubectl exec -n "$1" "$pod" -c "$container" -- sh -c "$count" || true
}

for ((check = 0; check < CHECKS; check++)); do
  agents=$(working "$1")
  [[ "$agents" != 0 ]] || { echo "No agent is working."; exit 0; }
  if [[ "$agents" =~ ^[0-9]+$ ]]; then
    echo "Waiting for agents to finish: $agents"
  else
    echo "Couldn't see whether an agent is working. Trying again."
  fi
  sleep "$SECONDS_BETWEEN"
done
echo "Gave up after an hour. Nothing was deployed." >&2
exit 1
