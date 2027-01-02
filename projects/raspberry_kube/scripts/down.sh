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
# The server first, because it costs money. Terraform shows each plan and asks again
for part in server:$PROVIDER dns:$DNS auth:$AUTH; do
  [[ -d infra/tf/${part%:*}/${part#*:} ]] || continue
  echo "== ${part%:*}"
  ./scripts/terraform.sh "${part%:*}" destroy
  [[ $part != server:* ]] || rm -f "$TARGET_FOLDER"/{server.env,inventory.yaml,kubeconfig.yaml,known_hosts}
done
if [[ $PROVIDER == existing ]]; then
  echo "The machines are your own, so erase them yourself: install a fresh operating system."
fi
[[ $DNS != manual ]] || { echo "Delete these DNS records:"; ./scripts/names.sh; }
[[ $AUTH != existing ]] || echo "Delete the applications in Auth0."
echo "Then delete the GitHub App, the Notion connection and the Claude key, if nothing else uses them."
