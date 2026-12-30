#!/bin/bash
# Creates .env.k3s from .env.host. Both use the same Auth0 application and GitHub
# App, but have their own secrets. Never replaces a value in an existing .env.k3s,
# but adds the Notion settings if you filled them in later.
set -euo pipefail

UI_HOST=${K3S_UI_HOST:-agents-k3s.jwnwilson.co.uk}
SHARED=(
  AUTH0_DOMAIN OAUTH2_PROXY_CLIENT_ID OAUTH2_PROXY_CLIENT_SECRET ALLOWED_EMAIL
  ACME_EMAIL GITHUB_APP_ID GITHUB_APP_INSTALLATION_ID GITHUB_REPOSITORIES
)

cd "$(dirname "$0")/.."
umask 077

create() {
  local name value content="UI_HOST=$UI_HOST"$'\n'
  for name in "${SHARED[@]}"; do
    value=$(./scripts/setting.sh "$name")
    content+="$name=$value"$'\n'
  done
  content+="OAUTH2_PROXY_COOKIE_SECRET=$(openssl rand -hex 16)"$'\n'
  content+="LOCAL_BACKEND_API_KEY=$(openssl rand -hex 32)"$'\n'
  printf '%s' "$content" > .env.k3s
  echo "Created .env.k3s"
}

add_notion() {
  local name names value content=""
  names=$(PYTHONPATH=src uv run --frozen python -c \
    'from harness.settings import NOTION; print(*NOTION)')
  for name in $names; do
    grep -q "^$name=." .env.k3s && continue
    # Notion is optional, so a missing value is fine here
    value=$(./scripts/setting.sh "$name" 2> /dev/null) || continue
    content+="$name=$value"$'\n'
  done
  [[ -n "$content" ]] || return 0
  [[ -z "$(tail -c 1 .env.k3s)" ]] || content=$'\n'"$content"
  printf '%s' "$content" >> .env.k3s
  echo "Added the Notion settings to .env.k3s"
}

[[ -f .env.k3s ]] || create
add_notion
PYTHONPATH=src uv run --frozen python -m harness.settings . --env-file .env.k3s
ui_host=$(ENV_FILE=.env.k3s ./scripts/setting.sh UI_HOST)
echo "Ready. In Auth0, allow this callback URL: https://$ui_host/oauth2/callback"
