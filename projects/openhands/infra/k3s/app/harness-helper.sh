#!/bin/sh
# Does each job of the harness helper once. Reads the settings each time, so new ones work
# without a restart.
for file in /etc/notion/*; do
  [ -f "$file" ] && export "$(basename "$file")=$(cat "$file")"
done
exec timeout 300 python3 -m harness_helper.interactor.openhands "$@"
