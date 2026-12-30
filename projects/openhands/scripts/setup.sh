#!/bin/bash
# Prepares this computer: checks the tools, creates the private files, generates
# the random secrets, then lists what is left to do. Safe to run again, and it
# never replaces a value that is already set.
set -euo pipefail

cd "$(dirname "$0")/.."
umask 077
todo=()

value_of() { sed -n "s/^$1=//p" .env.host; }

set_if_empty() { # name, value
  [[ -z "$(value_of "$1")" ]] || return 0
  local line content=""
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == "$1=" ]]; then line="$1=$2"; fi
    content+="$line"$'\n'
  done < .env.host
  printf '%s' "$content" > .env.host
  echo "Generated $1"
}

for tool in uv terraform aws gh dig openssl ssh; do
  command -v "$tool" > /dev/null || todo+=("Install $tool")
done

if [[ ! -f .env.host ]]; then
  cp .env.host.example .env.host
  echo "Created .env.host"
fi
chmod 600 .env.host
set_if_empty OAUTH2_PROXY_COOKIE_SECRET "$(openssl rand -hex 16)"
set_if_empty LOCAL_BACKEND_API_KEY "$(openssl rand -hex 32)"

public_key=${SSH_PUBLIC_KEY_FILE:-$HOME/.ssh/id_ed25519.pub}
if [[ -f infra/tf/terraform.tfvars ]]; then
  :
elif [[ -f "$public_key" ]]; then
  printf 'ssh_public_key = "%s"\n' "$(cut -d' ' -f1,2 "$public_key")" > infra/tf/terraform.tfvars
  echo "Created infra/tf/terraform.tfvars"
else
  todo+=("Create an SSH key with: ssh-keygen -t ed25519")
fi

while IFS='=' read -r name value || [[ -n "$name" ]]; do
  [[ "$name" != NOTION_* ]] || continue # Optional
  [[ "$name" =~ ^[A-Z0-9_]+$ && -z "$value" ]] && todo+=("Fill in $name in .env.host")
done < .env.host

if [[ -f github-app.pem ]]; then
  chmod 600 github-app.pem
else
  todo+=("Save the GitHub App's private key as github-app.pem")
fi
aws sts get-caller-identity > /dev/null 2>&1 || todo+=("Sign in to AWS with: aws login")
gh auth status > /dev/null 2>&1 || todo+=("Sign in to GitHub with: gh auth login")

if [[ ${#todo[@]} -eq 0 ]]; then
  echo "Ready. Next: make protect-main, then make up"
  exit 0
fi
echo "Still to do (README.md explains each one):"
printf '  - %s\n' "${todo[@]}"
exit 1
