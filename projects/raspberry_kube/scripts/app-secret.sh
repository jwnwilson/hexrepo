#!/bin/bash
# Copies an app's secrets between the cluster and GitHub, without showing them.
#
#   app-secret.sh to-github  <secret> <PREFIX>           run by the owner, once
#   app-secret.sh to-cluster <secret> <PREFIX> <key>...  run by each deploy
#
# The key auth0-domain with the prefix AIPET is AIPET_AUTH0_DOMAIN on GitHub.
set -euo pipefail

USAGE="Usage: app-secret.sh to-github|to-cluster <secret> <PREFIX> [key...]"
direction="${1:?$USAGE}"
secret="${2:?$USAGE}"
prefix="${3:?$USAGE}"
shift 3

github_name() {
  local name
  name="$(tr 'a-z-' 'A-Z_' <<< "$1")"
  echo "${prefix}_${name#"${prefix}"_}"
}

folder="$(mktemp -d)"
trap 'rm -rf "$folder"' EXIT
chmod 700 "$folder"

to_github() {
  kubectl get secret "$secret" -o json > "$folder/secret.json"
  # Files keep line breaks at the end of a value, which $(...) would remove
  python3 - "$folder" << 'PYTHON'
import base64, json, pathlib, sys

folder = pathlib.Path(sys.argv[1])
data = json.loads((folder / "secret.json").read_text())["data"]
if blank := [key for key, value in data.items() if not value]:
    sys.exit(f"Blank in the cluster, so nothing was copied: {', '.join(blank)}")
(folder / "values").mkdir()
for key, value in data.items():
    (folder / "values" / key).write_bytes(base64.b64decode(value))
PYTHON
  for file in "$folder"/values/*; do
    name="$(github_name "$(basename "$file")")"
    gh secret set "$name" --env production < "$file"
    echo "Copied $name"
  done
}

to_cluster() {
  local missing=() files=() key name
  for key in "$@"; do
    name="$(github_name "$key")"
    if [[ -z "${!name:-}" ]]; then
      missing+=("$name")
      continue
    fi
    printf '%s' "${!name}" > "$folder/$key"
    files+=("--from-file=$key=$folder/$key")
  done
  if [[ ${#missing[@]} -gt 0 ]]; then
    echo "Missing from GitHub's production environment, so nothing was changed: ${missing[*]}" >&2
    exit 1
  fi
  kubectl create secret generic "$secret" "${files[@]}" --dry-run=client -o yaml |
    kubectl apply -f -
}

case "$direction" in
  to-github) to_github ;;
  to-cluster)
    [[ $# -gt 0 ]] || { echo "$USAGE" >&2; exit 1; }
    to_cluster "$@"
    ;;
  *) echo "$USAGE" >&2; exit 1 ;;
esac
