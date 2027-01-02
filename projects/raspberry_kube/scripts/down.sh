#!/bin/bash
# Deletes what was made for the target outside its machines. Asks first.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
if [[ $PROTECTED == true || $TARGET == home ]]; then
  echo "$TARGET_NAME is protected, so nothing was changed. See PROTECTED in its target.env." >&2
  exit 1
fi
echo "Everything on $DOMAIN's cluster: sessions, sign-ins, and work not pushed to GitHub."
confirm "This can't be undone." || exit 1
if [[ $PROVIDER == existing ]]; then
  echo "The machines are your own, so erase them yourself: install a fresh operating system."
fi
[[ $DNS != manual ]] || { echo "Delete these DNS records:"; ./scripts/names.sh; }
[[ $AUTH != existing ]] || echo "Delete the applications in Auth0."
echo "Then delete the GitHub App, the Notion connection and the Claude key, if nothing else uses them."
