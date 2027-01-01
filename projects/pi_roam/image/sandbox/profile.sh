# shellcheck shell=sh
# Login shells read this after Debian's /etc/profile, which sets PATH again.
# Only a sandbox has this setting, so Pi Roam's own PATH stays as it was.
if [ -n "${OPEN_PR_SOCKET:-}" ]; then
  PATH=/opt/sandbox/bin:$PATH
fi
