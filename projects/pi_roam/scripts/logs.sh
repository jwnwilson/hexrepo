#!/bin/bash
# Shows recent logs. Hides sign-in links, because each one signs in as the owner.
set -euo pipefail

# shellcheck source=/dev/null
source "$(dirname "$0")/../../raspberry_kube/scripts/target.sh"

NAMESPACE=pi-roam
{
  kubectl logs -n "$NAMESPACE" roam-0 --all-containers --prefix --tail=100
  kubectl logs -n "$NAMESPACE" deployment/login --prefix --tail=50
} 2>&1 | sed -E 's#(/sign-in/[^/ ]*/)[^ ]*#\1<hidden>#g'
