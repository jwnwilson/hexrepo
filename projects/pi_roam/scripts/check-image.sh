#!/bin/bash
# Starts the image as locked down as on the cluster, and checks what it needs.
# Uses a made-up key and sends nothing to Claude.
set -euo pipefail

IMAGE=${1:?Name the image}
NAME=pi-roam-check-$$

OWNER=owner@example.com
key=$(mktemp -d)
echo "$OWNER" > "$key/OWNER_EMAIL"
chmod -R a+rX "$key"

cleanup() {
  docker rm -f "$NAME" > /dev/null 2>&1 || true
  rm -rf "$key"
}
trap cleanup EXIT
inside() { docker exec "$NAME" sh -c "$1"; }

docker run -d --name "$NAME" --platform linux/amd64 --read-only --cap-drop ALL \
  --security-opt no-new-privileges --tmpfs /tmp \
  --tmpfs /home/pi:uid=10001,gid=10001,mode=0700,exec \
  -v "$key:/etc/roam-key:ro" "$IMAGE" pi-roam server --host 0.0.0.0 --port 8799 --public-host pi.example.com > /dev/null
for _ in {1..45}; do
  inside "curl -fs -o /dev/null http://127.0.0.1:8799/healthz" 2> /dev/null && break
  sleep 1
done

check() { # description, script
  if inside "$2" > /dev/null 2>&1; then
    echo "ok    $1"
  else
    echo "FAIL  $1" >&2
    exit 1
  fi
}

address=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$NAME")
sign_in="curl -s -X POST -H 'Host: pi.example.com' -H 'X-Forwarded-Email: $OWNER' \
  http://$address:8799/_pi-roam/sign-in/auth0/"
login_signs_in() { # From another container, as the login service does
  [[ $(docker run --rm --platform linux/amd64 "$IMAGE" sh -c "$sign_in") == *'"token"'* ]]
}

check "is healthy" "curl -fs http://127.0.0.1:8799/healthz"
check "answers its commands" "pi-roam status | grep -q '1.12.0'"
check "makes sign-in links" "pi-roam login --link 2>&1 | grep -q /sign-in/owner/"
check "reads the Claude settings" "pi-roam config check 2>&1 | grep -qE '/providers/anthropic +applied'"
# As Kubernetes asks: at the container's own address, by the public name
check "answers a health check from outside" \
  "curl -fs -H 'Host: pi.example.com' http://\$(hostname -i):8799/healthz"
check "refuses other names" \
  "test \$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: other.example' http://127.0.0.1:8799/) = 403"
check "has the agent's tools" \
  "git --version && jq --version && rg --version && uv --version && docker compose version && docker buildx version && /usr/bin/gh --version"
check "loads the task plugin" \
  "pi-roam plugin list | grep -E 'hexrepo.agent-tasks +required'"
check "loads the Automations plugin" \
  "pi-roam plugin list | grep -E 'badlogic.automation +required'"
check "can run the task rules" \
  "PYTHONPATH=/opt/harness-helper/src /opt/harness-helper/.venv/bin/python -c 'import harness_helper.interactor.pi_roam'"
check "says when Notion isn't set up" \
  "notion-tasks check 2>&1 | grep -q 'No Notion settings'"
check "says on the board when Notion isn't set up" \
  "echo '{\"do\": \"list\"}' | notion-tasks board | grep -q \"Notion isn't set up on this server\""
check "switches Notion tasks on and off" \
  "on=\$HOME/.local/state/agent-tasks/on; notion-tasks resume && test -f \$on && notion-tasks pause && test ! -e \$on"
check "keeps the plugin and rules from the agent" \
  "for path in /opt /etc/pi /usr/local/bin/notion-tasks; do test -z \"\$(find \$path ! -user root -o -type f -perm /022 -o -type d -perm /022)\" || exit 1; done"
check "uses the GitHub token for git" "git config --system credential.https://github.com.helper"
check "refuses the agent as the owner" "$sign_in -o /dev/null -w '%{http_code}' | grep -qx 403"
login_signs_in || { echo "FAIL  signs in the owner after the login" >&2; exit 1; }
echo "ok    signs in the owner after the login"
