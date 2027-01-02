#!/bin/bash
# Prints one value from .env.roam. Usage: ./scripts/setting.sh UI_HOST
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=/dev/null
source ../raspberry_kube/scripts/target.sh
PYTHONPATH=../openhands/src uv run --frozen python -m harness.read_setting "$ROAM_SETTINGS" \
  "${1:?Name a setting}" --env-file .env.roam
