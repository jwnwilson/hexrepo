#!/bin/bash
# Runs a command with the settings and the login of the cluster that TARGET names:
#   TARGET=~/clusters/acme on-target.sh kubectl get nodes
set -euo pipefail

# shellcheck source=/dev/null
source "$(dirname "$0")/target.sh"
exec "$@"
