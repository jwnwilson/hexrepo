#!/bin/bash
# Creates .env.roam, and says what is missing in it. At home, it copies the OpenHands
# settings, because both use the same Auth0 application and GitHub App. Never changes
# a setting that is already there.
set -euo pipefail

OPENHANDS=../openhands
APP_KEY=github-app.pem
SHARED=(
  AUTH0_DOMAIN OAUTH2_PROXY_CLIENT_ID OAUTH2_PROXY_CLIENT_SECRET ALLOWED_EMAIL
  ACME_EMAIL GITHUB_APP_ID GITHUB_APP_INSTALLATION_ID GITHUB_REPOSITORIES
)

# Pi Roam has its own Notion connection and view, so these aren't copied
NOTION=(NOTION_TOKEN NOTION_DATABASE_ID NOTION_VIEW_ID)

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source ../raspberry_kube/scripts/target.sh
umask 077
settings=$ROAM_SETTINGS/.env.roam

create() {
  local name value content="UI_HOST=roam.$DOMAIN"$'\n'
  for name in "${SHARED[@]}"; do
    value=""
    if [[ "$TARGET" == home ]]; then value=$("$OPENHANDS/scripts/setting.sh" "$name"); fi
    [[ "$TARGET" == home || "$name" != GITHUB_REPOSITORIES ]] || value=${REPOSITORY#*/}
    content+="$name=$value"$'\n'
  done
  content+="OAUTH2_PROXY_COOKIE_SECRET=$(openssl rand -hex 16)"$'\n'
  content+="ANTHROPIC_API_KEY="$'\n'
  printf '%s' "$content" > "$settings"
  echo "Created $settings"
}

[[ -f "$settings" ]] || create
# So that a new name never joins a last line that was edited by hand
[[ -z $(tail -c 1 "$settings") ]] || echo >> "$settings"
for name in "${NOTION[@]}"; do
  grep -q "^$name=" "$settings" || echo "$name=" >> "$settings"
done
# A link, so there is only one copy of the key
[[ "$TARGET" != home || -e "$APP_KEY" ]] || ln -s "$OPENHANDS/$APP_KEY" "$APP_KEY"

if grep -qx 'ANTHROPIC_API_KEY=' "$settings"; then
  echo "Copy a Claude API key, then run: make secret NAME=ANTHROPIC_API_KEY"
else
  PYTHONPATH=../openhands/src uv run --frozen python -m harness.settings "$ROAM_SETTINGS" \
    --env-file .env.roam --service roam
  echo "The settings are complete."
fi
ui_host=$(./scripts/setting.sh UI_HOST)
echo "In Auth0, allow this callback URL: https://$ui_host/oauth2/callback"
