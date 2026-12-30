#!/bin/sh
# Runs the Notion service once. Reads the settings each time, so new ones work
# without restarting OpenHands.
for file in /etc/notion/*; do
  [ -f "$file" ] && export "$(basename "$file")=$(cat "$file")"
done
exec timeout 300 python3 -m notion_station.main "$@"
