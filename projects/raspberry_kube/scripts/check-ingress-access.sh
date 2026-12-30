#!/bin/bash
# Checks that the ingress controllers reach a login, and nothing behind it:
#   check-ingress-access.sh <login> <address that must not answer>...
# Reaching the login first proves that the network, and nc, work.
set -euo pipefail

# shellcheck disable=SC2016 # The pod expands these, not this script
check='nc -z -w 5 "${1%:*}" "${1#*:}" || exit 1; shift
  for address; do
    if answer=$(nc -z -w 5 "${address%:*}" "${address#*:}" 2>&1); then
      echo "$address answers" >&2; exit 1
    fi
    case "$answer" in *"bad address"*) echo "$answer" >&2; exit 1 ;; esac
  done'
checked=0
for controller in default/ingress-nginx-controller traefik/traefik; do
  found=$(kubectl get deployment -n "${controller%/*}" "${controller#*/}" --ignore-not-found -o name)
  [[ -n $found ]] || continue
  kubectl exec -n "${controller%/*}" "$found" -- sh -c "$check" sh "$@"
  checked=$((checked + 1))
done
[[ $checked -gt 0 ]] || { echo "Found no ingress controller." >&2; exit 1; }
