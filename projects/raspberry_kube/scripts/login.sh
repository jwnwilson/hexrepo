#!/bin/bash
# Makes the target's login applications, and saves their settings without showing them:
# Pi Roam's in .env.roam, and Rancher's in rancher-login.env, for you to copy.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
[[ -f $ROAM_SETTINGS/.env.roam ]] || make -s -C ../pi_roam setup
./scripts/terraform.sh auth apply
umask 077
./scripts/terraform.sh auth output | python3 -c '
import json, os, pathlib, sys

folder, settings = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
logins = json.load(sys.stdin)["logins"]["value"]
roam, rancher = logins["roam"], logins["rancher"]
if not all(one[name] for one in (roam, rancher) for name in ("domain", "client_id", "client_secret")):
    sys.exit("The login has no secret. Give the account in accounts.env every permission in docs/new-target.md, then try again.")
new = {
    "AUTH0_DOMAIN": roam["domain"],
    "OAUTH2_PROXY_CLIENT_ID": roam["client_id"],
    "OAUTH2_PROXY_CLIENT_SECRET": roam["client_secret"],
}
lines = settings.read_text().splitlines()
kept = [line for line in lines if line.split("=", 1)[0] not in new]
temporary = settings.with_name(settings.name + ".new")
temporary.write_text("\n".join([*kept, *(f"{k}={v}" for k, v in new.items())]) + "\n")
os.replace(temporary, settings)
(folder / "rancher-login.env").write_text(
    "# Copy these into Rancher: see docs/new-target.md\n"
    f"ISSUER=https://{rancher['"'"'domain'"'"']}/\n"
    f"CLIENT_ID={rancher['"'"'client_id'"'"']}\nCLIENT_SECRET={rancher['"'"'client_secret'"'"']}\n"
)
' "$TARGET_FOLDER" "$ROAM_SETTINGS/.env.roam"
echo "Saved Pi Roam's login in .env.roam, and Rancher's in $TARGET_FOLDER/rancher-login.env"
