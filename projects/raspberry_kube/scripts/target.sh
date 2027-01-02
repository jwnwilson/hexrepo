# shellcheck shell=bash
# Reads the settings of the cluster that TARGET names, for other scripts to source:
# "home" if it isn't set, or the full path of a folder outside this public repo.
# Exports each setting, and where that cluster's private files are.

target_settings="DOMAIN AGENT_NODE AGENT_NODE_MEMORY_GB REPOSITORY PI_ROAM_IMAGE APPS"
target_settings+=" PROVIDER ENTRY DNS AUTH MONITORING CERTIFICATES PROTECTED"
target_optional="ADDRESS ADMIN_ADDRESSES BLOCKED_ADDRESSES ACME_EMAIL OTHER_APPS PROVIDER_ADDRESSES"
target_optional+=" SSH_KEY"

target_fail() {
  echo "$1" >&2
  return 1
}

# Anything else could end up as code in a manifest, a script or a file name
target_pattern() { # name
  local label='[a-z0-9]([a-z0-9-]*[a-z0-9])?' address='[0-9]{1,3}(\.[0-9]{1,3}){3}'
  case "$1" in
    DOMAIN) echo "$label(\\.$label)+" ;;
    AGENT_NODE) echo "[a-z]([a-z0-9-]*[a-z0-9])?" ;;
    AGENT_NODE_MEMORY_GB) echo '[0-9]+(\.[0-9])?' ;;
    REPOSITORY) echo '[A-Za-z0-9-]+/[A-Za-z0-9._-]+' ;;
    PI_ROAM_IMAGE) echo '[a-z0-9.-]+(/[a-z0-9._-]+)+' ;;
    APPS) echo '(openhands )?pi_roam' ;;
    OTHER_APPS) echo '(aipet|llm_training_service| )*' ;;
    PROVIDER | DNS | AUTH) echo '[a-z0-9]+' ;;
    ENTRY) echo 'tunnel|direct' ;;
    MONITORING | PROTECTED) echo 'true|false' ;;
    CERTIFICATES) echo 'test|real' ;;
    ADDRESS) echo "$address" ;;
    # Not the whole internet by mistake
    ADMIN_ADDRESSES) echo "$address/([89]|[12][0-9]|3[0-2])( $address/([89]|[12][0-9]|3[0-2]))*" ;;
    SSH_KEY) echo '[A-Za-z0-9._/~-]+\.pub' ;;
    ACME_EMAIL) echo '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+' ;;
    BLOCKED_ADDRESSES | PROVIDER_ADDRESSES) echo "($address( $address)*)?" ;;
    *) return 1 ;;
  esac
}

# Never runs the file, and never shows a value, because it is private
read_settings() { # file
  local line name value pattern
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ -n "$line" && "$line" != \#* ]] || continue
    name=${line%%=*} value=${line#*=}
    value=${value#\"} value=${value%\"}
    [[ "$line" == *=* && " $target_settings $target_optional " == *" $name "* ]] ||
      { target_fail "$1 has a line that isn't a setting: ${name%% *}"; return 1; }
    pattern=$(target_pattern "$name")
    [[ "$value" =~ ^($pattern)$ ]] || { target_fail "$name in $1 isn't usable"; return 1; }
    export "$name=$value"
  done < "$1"
}

# Each says how a part is made. Beside these, a folder of Terraform can make it
check_choices() {
  local terraform=$1/infra/tf
  [[ "$PROVIDER" == existing || -d "$terraform/server/$PROVIDER" ]] ||
    { target_fail "PROVIDER must be existing, or a folder in infra/tf/server"; return 1; }
  [[ "$DNS" == manual || "$DNS" == route53 || -d "$terraform/dns/$DNS" ]] ||
    { target_fail "DNS must be manual, route53, or a folder in infra/tf/dns"; return 1; }
  [[ "$AUTH" == existing || -d "$terraform/auth/$AUTH" ]] ||
    { target_fail "AUTH must be existing, or a folder in infra/tf/auth"; return 1; }
  # Or SSH and Rancher would be open to everybody
  [[ "$ENTRY" == tunnel || -n "${ADMIN_ADDRESSES-}" ]] ||
    { target_fail "ENTRY=direct needs ADMIN_ADDRESSES, who may use SSH and Rancher"; return 1; }
}

# Asks before something that changes a cluster
confirm() { # what it does
  local name
  read -rp "$1 Type $CONFIRM_WORD to go on: " name || name=""
  [[ "$name" == "$CONFIRM_WORD" ]] || { echo "Nothing was changed." >&2; return 1; }
}

read_target() {
  local kube repo folder name
  kube=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
  repo=$(cd "$kube/../.." && pwd -P)
  # Not if it is empty: that is a mistake, such as a variable with a typing error
  TARGET=${TARGET-home}
  # zsh and make leave the ~ of TARGET=~/folder as it is
  # shellcheck disable=SC2088
  [[ "$TARGET" != "~/"* ]] || TARGET=$HOME/${TARGET#*/}
  case "$TARGET" in
    home | example) folder=$kube/targets/$TARGET ;;
    /*)
      folder=$(cd "$TARGET" 2> /dev/null && pwd -P) ||
        { target_fail "There is no folder $TARGET"; return 1; }
      [[ "$folder/" != "$repo/"* ]] ||
        { target_fail "Keep $TARGET outside this repo, which is public"; return 1; }
      # Another checkout of it, such as the one that this worktree belongs to
      name=$(git -C "$folder" rev-parse --path-format=absolute --git-common-dir 2> /dev/null) || name=""
      [[ -z "$name" || "$name" != "$(git -C "$kube" rev-parse --path-format=absolute --git-common-dir 2> /dev/null)" ]] ||
        { target_fail "Keep $TARGET outside this repo, which is public"; return 1; }
      TARGET=$folder ;;
    *) target_fail "TARGET must be home, or a folder's full path"; return 1 ;;
  esac
  [[ -f "$folder/target.env" ]] || { target_fail "There is no $folder/target.env"; return 1; }
  # Or one that is missing could come from the caller's own environment
  for name in $target_settings $target_optional; do unset "$name"; done
  read_settings "$folder/target.env" || return 1
  # What scripts/server.sh found out about a server that it made
  if [[ -f "$folder/server.env" ]]; then read_settings "$folder/server.env" || return 1; fi
  for name in $target_settings; do
    [[ -n "${!name-}" ]] || { target_fail "$folder/target.env has no $name"; return 1; }
  done

  check_choices "$kube" || return 1

  ADDRESS=${ADDRESS-} ADMIN_ADDRESSES=${ADMIN_ADDRESSES-} ACME_EMAIL=${ACME_EMAIL-}
  BLOCKED_ADDRESSES="${BLOCKED_ADDRESSES-} ${PROVIDER_ADDRESSES-}" OTHER_APPS=${OTHER_APPS-}
  # Each with its own name, or a certificate from the other one would stay
  CERTIFICATE_ISSUER=letsencrypt
  [[ "$CERTIFICATES" == real ]] || CERTIFICATE_ISSUER=letsencrypt-test
  TARGET_NAME=$(basename "$folder")
  TARGET_FOLDER=$folder
  if [[ "$TARGET" == home ]]; then
    # Where they were before there were targets
    ROAM_SETTINGS=$(dirname "$kube")/pi_roam
    INVENTORY=${INVENTORY:-$kube/infra/nodes/inventory.yaml}
    # A rebuilt one, beside the cluster that is running and its login
    NEW_LOGIN=${NEW_CLUSTER:-$HOME/.kube/new-cluster.yaml}
    CONFIRM_WORD=new-cluster
  elif [[ "$TARGET" == example ]]; then
    # It is only for looking at its manifests, because this repo is public. Nothing can be
    # written or read below a file
    ROAM_SETTINGS=/dev/null/example
    export KUBECONFIG=/dev/null/example
    INVENTORY=/dev/null/example
    NEW_LOGIN=$KUBECONFIG
    CONFIRM_WORD=example
  else
    ROAM_SETTINGS=$folder
    # Never the usual login, which belongs to home. Without this file, kubectl fails
    export KUBECONFIG=$folder/kubeconfig.yaml
    INVENTORY=$folder/inventory.yaml
    NEW_LOGIN=$KUBECONFIG
    CONFIRM_WORD=$TARGET_NAME
  fi
  export TARGET TARGET_NAME TARGET_FOLDER ROAM_SETTINGS INVENTORY NEW_LOGIN CONFIRM_WORD
  export ADDRESS ADMIN_ADDRESSES ACME_EMAIL BLOCKED_ADDRESSES OTHER_APPS CERTIFICATE_ISSUER
}

read_target || exit 1
