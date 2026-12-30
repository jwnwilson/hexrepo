#!/bin/bash
# Saves the clipboard as one setting in .env.host, or in the file named by
# ENV_FILE, without showing it.
# Usage: ./scripts/save-setting.sh HCLOUD_TOKEN
set -euo pipefail

cd "$(dirname "$0")/.."
name=${1:?Name the setting to save}
env_file=${ENV_FILE:-.env.host}
value=$(pbpaste)

is_new=false
grep -q "^$name=" "$env_file" || is_new=true
# A setting added to the example since the file was made
if $is_new && ! grep -qs "^$name=" "$env_file.example"; then
  echo "$name is not a setting in $env_file" >&2
  exit 1
fi
if [[ ! "$value" =~ ^[A-Za-z0-9_-]{32,}$ ]]; then
  echo "The clipboard doesn't look like a secret. Copy it again." >&2
  exit 1
fi

umask 077
new_file=$(mktemp "$env_file.XXXXXX")
trap 'rm -f "$new_file"' EXIT
{
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == "$name="* ]]; then line="$name=$value"; fi
    printf '%s\n' "$line"
  done < "$env_file"
  if $is_new; then printf '%s\n' "$name=$value"; fi
} > "$new_file"
mv "$new_file" "$env_file"
pbcopy < /dev/null
echo "Saved $name (${#value} characters) and cleared the clipboard."
