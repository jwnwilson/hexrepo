#!/bin/bash
# Creates .env.roam from the OpenHands settings. Both use the same Auth0
# application and GitHub App. Never changes a setting that is already there.
set -euo pipefail

UI_HOST=${ROAM_UI_HOST:-roam.jwnwilson.co.uk}
OPENHANDS=../openhands
APP_KEY=github-app.pem
SHARED=(
  AUTH0_DOMAIN OAUTH2_PROXY_CLIENT_ID OAUTH2_PROXY_CLIENT_SECRET ALLOWED_EMAIL
  ACME_EMAIL GITHUB_APP_ID GITHUB_APP_INSTALLATION_ID GITHUB_REPOSITORIES
)

# Pi Roam has its own Notion connection and view, so these aren't copied
NOTION=(NOTION_TOKEN NOTION_DATABASE_ID NOTION_VIEW_ID)

cd "$(dirname "$0")/.."
umask 077

create() {
  local name value content="UI_HOST=$UI_HOST"$'\n'
  for name in "${SHARED[@]}"; do
    value=$("$OPENHANDS/scripts/setting.sh" "$name")
    content+="$name=$value"$'\n'
  done
  content+="OAUTH2_PROXY_COOKIE_SECRET=$(openssl rand -hex 16)"$'\n'
  content+="ANTHROPIC_API_KEY="$'\n'
  printf '%s' "$content" > .env.roam
  echo "Created .env.roam"
}

[[ -f .env.roam ]] || create
# So that a new name never joins a last line that was edited by hand
[[ -z $(tail -c 1 .env.roam) ]] || echo >> .env.roam
for name in "${NOTION[@]}"; do
  grep -q "^$name=" .env.roam || echo "$name=" >> .env.roam
done
# A link, so there is only one copy of the key
[[ -e "$APP_KEY" ]] || ln -s "$OPENHANDS/$APP_KEY" "$APP_KEY"

if grep -qx 'ANTHROPIC_API_KEY=' .env.roam; then
  echo "Copy a Claude API key, then run: make secret NAME=ANTHROPIC_API_KEY"
else
  PYTHONPATH=../openhands/src uv run --frozen python -m harness.settings . \
    --env-file .env.roam --service roam
  echo "The settings are complete."
fi
ui_host=$(./scripts/setting.sh UI_HOST)
echo "In Auth0, allow this callback URL: https://$ui_host/oauth2/callback"
