#!/bin/bash
# Prints what Pi Roam last wrote about a sandbox, or nothing if it doesn't list it:
#   sandbox-status.sh sandbox-0 <state|publicKey>
# Fails if Pi Roam has stopped looking, because an old answer may be wrong.
set -euo pipefail

# shellcheck source=/dev/null
source "$(dirname "$0")/../../raspberry_kube/scripts/target.sh"

NAMESPACE=pi-roam
FILE=/home/pi/.local/state/sandboxes/status.json
MAX_AGE=5 # Minutes. Pi Roam writes it about every 30 seconds

sandbox=${1:?Name a sandbox}
field=${2:?Name a field}

if ! status=$(kubectl exec -n "$NAMESPACE" roam-0 -c roam -- sh -c \
  "test -n \"\$(find $FILE -mmin -$MAX_AGE)\" && cat $FILE"); then
  echo "Pi Roam hasn't said in the last $MAX_AGE minutes what its sandboxes are doing." >&2
  exit 1
fi

python3 -c '
import json, sys

name, field = sys.argv[1:]
try:
    listed = json.load(sys.stdin)["sandboxes"]
    found = [one.get(field) or "" for one in listed if one["name"] == name]
except (ValueError, KeyError, TypeError, AttributeError):
    sys.exit("Pi Roam wrote something else than the state of its sandboxes.")
print(*found, sep="\n")
' "$sandbox" "$field" <<< "$status"
