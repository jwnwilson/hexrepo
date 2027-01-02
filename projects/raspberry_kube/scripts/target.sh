# shellcheck shell=bash
# Reads the settings of the cluster that TARGET names, for other scripts to source:
# "home" if it isn't set, or the full path of a folder outside this public repo.
# Exports each setting, and where that cluster's private files are.

target_settings="DOMAIN AGENT_NODE AGENT_NODE_MEMORY_GB REPOSITORY PI_ROAM_IMAGE APPS"
target_optional="BLOCKED_ADDRESSES"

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
    BLOCKED_ADDRESSES) echo "($address( $address)*)?" ;;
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
  for name in $target_settings; do
    [[ -n "${!name-}" ]] || { target_fail "$folder/target.env has no $name"; return 1; }
  done

  BLOCKED_ADDRESSES=${BLOCKED_ADDRESSES-}
  TARGET_NAME=$(basename "$folder")
  TARGET_FOLDER=$folder
  if [[ "$TARGET" == home ]]; then
    # Where they were before there were targets
    ROAM_SETTINGS=$(dirname "$kube")/pi_roam
  elif [[ "$TARGET" == example ]]; then
    # It is only for looking at its manifests, because this repo is public. Nothing can be
    # written or read below a file
    ROAM_SETTINGS=/dev/null/example
    export KUBECONFIG=/dev/null/example
  else
    ROAM_SETTINGS=$folder
    # Never the usual login, which belongs to home. Without this file, kubectl fails
    export KUBECONFIG=$folder/kubeconfig.yaml
  fi
  export TARGET TARGET_NAME TARGET_FOLDER ROAM_SETTINGS BLOCKED_ADDRESSES
}

read_target || exit 1
