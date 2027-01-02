#!/bin/bash
# Prints every name that Pi Roam and Rancher need in DNS, for the target
set -euo pipefail

# shellcheck source=/dev/null
source "$(dirname "$0")/target.sh"
for name in rancher roam sandbox-pi-{1..5}; do echo "$name.$DOMAIN"; done
