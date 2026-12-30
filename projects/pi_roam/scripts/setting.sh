#!/bin/bash
# Prints one value from .env.roam. Usage: ./scripts/setting.sh UI_HOST
set -euo pipefail

cd "$(dirname "$0")/.."
PYTHONPATH=../openhands/src uv run --frozen python -m harness.read_setting . \
  "${1:?Name a setting}" --env-file .env.roam
