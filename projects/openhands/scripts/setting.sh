#!/bin/bash
# Prints one value from .env.host, or from the file named by ENV_FILE.
# Usage: ./scripts/setting.sh UI_HOST
set -euo pipefail

cd "$(dirname "$0")/.."
PYTHONPATH=src uv run --frozen python -m harness.read_setting . "${1:?Name a setting}" \
  --env-file "${ENV_FILE:-.env.host}"
