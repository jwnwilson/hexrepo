#!/bin/bash
# Points the target's names at its cluster. Shows the changes and asks first.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source scripts/target.sh
address=$(./scripts/entry-address.sh)
case "$DNS" in
  route53) # Home's, whose folders are older than targets
    make -s dns-apply
    make -s -C ../openhands k3s-apply
    make -s -C ../pi_roam apply ;;
  manual)
    echo "Make these records where you manage $DOMAIN, each with type A:"
    ./scripts/names.sh | sed "s/$/  $address/"
    wrong() {
      local name found
      for name in $(./scripts/names.sh); do
        found=$(dig +short @1.1.1.1 "$name" A | sort -u) || found=""
        [[ $found == "$address" ]] || echo "$name"
      done
    }
    until [[ -z $(wrong) ]]; do
      echo "Not there yet: $(wrong | tr '\n' ' ')"
      read -rp "Press Enter to look again, or Ctrl+C to stop. " || exit 1
    done
    echo "They all point at the cluster." ;;
  *) ./scripts/terraform.sh dns apply ;;
esac
