#!/bin/bash
# Makes or deletes one part of a target with Terraform: its server, DNS records or
# login. target.env chooses which folder in infra/tf/<part>. Terraform shows its plan
# and asks first. The state stays in the target's own folder, because it has secrets.
# Usage: terraform.sh server | dns | auth  plan | apply | destroy | output
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
part=${1:-} action=${2:-}
case "$part" in
  server) choice=$PROVIDER ;;
  dns) choice=$DNS ;;
  auth) choice=$AUTH ;;
  *) echo "Usage: terraform.sh server | dns | auth  plan | apply | destroy | output" >&2; exit 2 ;;
esac
code=infra/tf/$part/$choice
[[ -d $code ]] || { echo "$TARGET_NAME makes its $part without Terraform." >&2; exit 1; }
[[ $TARGET == /* ]] || { echo "Only for a target outside this repo." >&2; exit 1; }

# The accounts, such as an API key. Only Terraform gets them
accounts=$TARGET_FOLDER/accounts.env
if [[ -f $accounts ]]; then
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line =~ ^([A-Z][A-Z0-9_]*)=(.*)$ ]] || continue
    [[ -z ${BASH_REMATCH[2]} || ${BASH_REMATCH[1]} == PATH ]] || export "${BASH_REMATCH[1]}=${BASH_REMATCH[2]}"
  done < "$accounts"
fi
names=$(./scripts/names.sh | python3 -c 'import json, sys; print(json.dumps(sys.stdin.read().split()))')
export TF_VAR_name=$TARGET_NAME TF_VAR_domain=$DOMAIN TF_VAR_names=$names
if [[ $part == server ]]; then
  key=${SSH_KEY:-$HOME/.ssh/id_ed25519.pub}
  [[ -s $key ]] || { echo "There is no SSH key $key. Make one with ssh-keygen, or add SSH_KEY=<file>.pub" >&2; exit 1; }
  TF_VAR_ssh_public_key=$(< "$key")
  TF_VAR_exists=$([[ -s $TARGET_FOLDER/server.env ]] && echo true || echo false)
  export TF_VAR_ssh_public_key TF_VAR_exists
elif [[ $part == dns && $action != destroy && $action != output ]]; then
  TF_VAR_address=$(./scripts/entry-address.sh)
  export TF_VAR_address
elif [[ $part == dns ]]; then
  # The server may be gone already, and this needs no real one
  export TF_VAR_address=192.0.2.1
fi

umask 077
mkdir -p "$TARGET_FOLDER/terraform"
export TF_DATA_DIR=$TARGET_FOLDER/terraform/$part
run() { terraform -chdir="$code" "$@"; }
run init -input=false -reconfigure -lockfile=readonly \
  -backend-config="path=$TARGET_FOLDER/terraform/$part.tfstate" > /dev/null
options=()
[[ ! -f $TARGET_FOLDER/$part.tfvars ]] || options=(-var-file="$TARGET_FOLDER/$part.tfvars")
case "$action" in
  plan | apply | destroy) run "$action" ${options[@]+"${options[@]}"} ;;
  output) run output -json ;;
  *) echo "Say plan, apply, destroy or output." >&2; exit 2 ;;
esac
