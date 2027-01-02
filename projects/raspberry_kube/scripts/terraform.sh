#!/bin/bash
# Makes or deletes one part of a target with Terraform: its server, DNS records or
# login. target.env chooses which folder in infra/tf/<part>. Terraform shows its plan
# and asks first. The state stays in the target's own folder, because it has secrets.
# "destroy" goes by what was made, also if target.env has changed since.
# Usage: terraform.sh server | dns | auth  plan | apply | destroy | output
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
usage() { echo "Usage: terraform.sh server | dns | auth  plan | apply | destroy | output" >&2; exit 2; }
part=${1:-} action=${2:-}
case "$part" in
  server) choice=$PROVIDER ;;
  dns) choice=$DNS ;;
  auth) choice=$AUTH ;;
  *) usage ;;
esac
[[ " plan apply destroy output " == *" $action "* ]] || usage
[[ $TARGET == /* ]] || { echo "Only for a target outside this repo." >&2; exit 1; }
states=$TARGET_FOLDER/terraform

# Prints what a state has, such as "some_kind.server"
made() { # state
  python3 -c 'import json, sys
for one in json.load(open(sys.argv[1]))["resources"]:
    if one["mode"] == "managed" and one["instances"]:
        print(one["type"] + "." + one["name"])' "$1"
}

# The accounts, such as an API key. Only Terraform gets them
read_accounts() {
  local line value
  [[ -f $TARGET_FOLDER/accounts.env ]] || return 0
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line =~ ^((SCW|AUTH0|ARM|AWS|HCLOUD|DIGITALOCEAN)_[A-Z0-9_]+)=(.*)$ ]] || continue
    value=${BASH_REMATCH[3]}
    value=${value#\"} value=${value%\"}
    # Or your own shell could fill in another account
    unset "${BASH_REMATCH[1]}"
    [[ -z $value ]] || export "${BASH_REMATCH[1]}=$value"
  done < "$TARGET_FOLDER/accounts.env"
}

run_in() { # provider, action
  local code=infra/tf/$part/$1 state=$states/$part-$1.tfstate options=() has=""
  # Without it, every target would share one state in this repo
  if ! grep -qs '^ *backend "local" {}' "$code"/*.tf; then
    echo "$code must exist, and have: backend \"local\" {}" >&2
    return 1
  fi
  if [[ -f $state ]]; then has=$(made "$state") || return 1; fi
  if [[ $part == server ]]; then
    TF_VAR_exists=false
    [[ $'\n'$has$'\n' != *.server$'\n'* ]] || TF_VAR_exists=true
    export TF_VAR_exists
  fi
  export TF_DATA_DIR=$states/$part-$1
  terraform -chdir="$code" init -input=false -reconfigure -lockfile=readonly \
    -backend-config="path=$state" > /dev/null || return 1
  [[ ! -f $TARGET_FOLDER/$part.tfvars ]] || options=(-var-file="$TARGET_FOLDER/$part.tfvars")
  if [[ $2 == output ]]; then terraform -chdir="$code" output -json; return; fi
  terraform -chdir="$code" "$2" ${options[@]+"${options[@]}"} && return
  if [[ $part == server && -f $state ]]; then
    has=$(made "$state") || has=.server
    [[ $'\n'$has$'\n' != *.server$'\n'* ]] ||
      echo "There is a server, and it costs money. Run this again, or make down to delete it." >&2
  fi
  return 1
}

umask 077
mkdir -p "$states"
read_accounts
names=$(./scripts/names.sh | python3 -c 'import json, sys; print(json.dumps(sys.stdin.read().split()))')
export TF_VAR_name=$TARGET_NAME TF_VAR_domain=$DOMAIN TF_VAR_names=$names
if [[ $part == server ]]; then
  TF_VAR_ssh_public_key=$(./scripts/ssh-key.sh public)
  # For a provider with a firewall of its own
  TF_VAR_admin_addresses=$(python3 -c 'import json, sys; print(json.dumps(sys.argv[1].split()))' "$ADMIN_ADDRESSES")
  export TF_VAR_ssh_public_key TF_VAR_admin_addresses
elif [[ $part == dns ]]; then
  # To delete records it doesn't matter, and the server may be gone already
  TF_VAR_address=192.0.2.1
  if [[ $action == plan || $action == apply ]]; then TF_VAR_address=$(./scripts/entry-address.sh); fi
  export TF_VAR_address
fi

for state in "$states/$part"-*.tfstate; do
  [[ -f $state ]] || continue
  maker=${state##*/"$part"-} maker=${maker%.tfstate}
  has=$(made "$state")
  if [[ $action == destroy ]]; then
    [[ -z $has ]] || run_in "$maker" destroy
  elif [[ $maker != "$choice" && -n $has ]]; then
    echo "$maker made the $part of $TARGET_NAME. Run make down before you change to $choice." >&2
    exit 1
  fi
done
[[ $action != destroy ]] || exit 0
run_in "$choice" "$action"
