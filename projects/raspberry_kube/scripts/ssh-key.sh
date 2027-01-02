#!/bin/bash
# Prints the key for a server that is rented: its text, or the private one's file if it
# is on this computer. Choose another than the usual one with SSH_KEY in target.env.
# Usage: ssh-key.sh public | private-file
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
key=${SSH_KEY:-~/.ssh/id_ed25519.pub}
# A setting is only text, so its ~ is still there
# shellcheck disable=SC2088
[[ $key != "~/"* ]] || key=$HOME/${key#*/}
if [[ ! -s $key ]]; then
  echo "There is no SSH key $key. Make one with ssh-keygen, or name yours in target.env: SSH_KEY=~/.ssh/<file>.pub" >&2
  exit 1
fi
if [[ ${1:-} == public ]]; then cat "$key"; elif [[ -f ${key%.pub} ]]; then echo "${key%.pub}"; fi
