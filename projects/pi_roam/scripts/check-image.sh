#!/bin/bash
# Starts the image as locked down as on the cluster, and checks what it needs.
# Uses a made-up key and sends nothing to Claude.
set -euo pipefail

IMAGE=${1:?Name the image}
NAME=pi-roam-check-$$

cleanup() { docker rm -f "$NAME" > /dev/null 2>&1 || true; }
trap cleanup EXIT
inside() { docker exec "$NAME" sh -c "$1"; }

docker run -d --name "$NAME" --platform linux/amd64 --read-only --cap-drop ALL \
  --security-opt no-new-privileges --tmpfs /tmp \
  --tmpfs /home/pi:uid=10001,gid=10001,mode=0700,exec \
  "$IMAGE" pi-roam server --host 0.0.0.0 --port 8799 --public-host pi.example.com > /dev/null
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
check "uses the GitHub token for git" "git config --system credential.https://github.com.helper"
