#!/bin/bash
# Checks the running server from outside, then the agent's limits from inside.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
server_ip=$(terraform -chdir=infra/tf output -raw server_ip) || exit 1
ui_host=$(./scripts/setting.sh UI_HOST) || exit 1
failures=0

check() { # description, command...
  local description=$1
  shift
  if "$@" > /dev/null 2>&1; then
    echo "ok    $description"
  else
    echo "FAIL  $description"
    failures=$((failures + 1))
  fi
}

on_server() { ssh -o BatchMode=yes "ops@$server_ip" "$@"; }
status_of() { curl -s -o /dev/null -m 15 -w '%{http_code}' "https://$ui_host$1"; }
needs_login() { [[ $(status_of "$1") =~ ^(302|401|403)$ ]]; }
# OpenHands' login would redirect instead, so this also finds a missing route
board_needs_login() { [[ $(status_of /board-api/ask) == 401 ]]; }
# -G limits the connection attempt on macOS. -w alone waits over a minute.
is_closed() { ! nc -z -G 3 -w 3 "$server_ip" "$1"; }
# Negated on the server, so a lost connection fails the check
agent_cannot() { on_server "! sudo -u agent $1"; }
ask_board='curl -fsS -m 20 -o /dev/null --unix-socket /run/task-board/board.sock http://board/board-api/health'
only_expected_ports() {
  local open
  open=$(nmap -Pn -p- --min-rate 2000 --open -oG - "$server_ip" | grep -oE '[0-9]+/open' | sort -u | tr '\n' ' ')
  [[ "$open" == "22/open 443/open " ]]
}

# After a first install, Let's Encrypt and OpenHands can each need a minute
for _ in {1..12}; do
  curl -s -o /dev/null -m 10 "https://$ui_host/" &&
    on_server curl -fs -o /dev/null http://127.0.0.1:8000/ && break
  sleep 10
done

check "certificate is valid" curl -sS -o /dev/null -m 15 "https://$ui_host/"
for path in / /api/settings /api/automation/v1 /vscode/ /sockets; do
  check "$path needs login" needs_login "$path"
done
check "/board-api/ask needs its own login" board_needs_login
for port in 80 3001 4180 4181 8000 18000 18001; do
  check "port $port is closed" is_closed "$port"
done
if command -v nmap > /dev/null; then
  check "only ports 22 and 443 are open" only_expected_ports
else
  echo "skip  full port scan (brew install nmap)"
fi

check "OpenHands is running" on_server systemctl is-active --quiet agent-canvas
check "OpenHands accepts its public name" on_server "curl -fsS -o /dev/null -H 'Host: $ui_host' http://127.0.0.1:8000/"
check "OpenHands still needs its own key" on_server "test \$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: $ui_host' http://127.0.0.1:8000/api/settings) = 401"
check "agent has a GitHub token" on_server sudo -u agent test -r /run/harness/github-token
check "agent has its own Docker" on_server sudo -u agent DOCKER_HOST=unix:///run/user/1100/docker.sock docker info
check "agent cannot read the server's secrets" agent_cannot "ls /etc/harness"
check "agent cannot read the harness helper's records" agent_cannot "ls /var/lib/private"
check "harness helper has not failed" on_server "! systemctl is-failed --quiet harness-helper"
if on_server sudo test ! -e /etc/harness/notion.env; then
  echo "skip  task board (Notion is not set up)"
else
  # As the user of the container board-login, because root can open any socket
  check "login can reach the task board" on_server "sudo -u '#65532' $ask_board"
fi
check "agent cannot reach the task board" agent_cannot "$ask_board"
check "agent cannot use root's Docker" agent_cannot "docker -H unix:///var/run/docker.sock ps"
check "agent cannot become root" agent_cannot "sudo -n true"

[[ $failures -eq 0 ]] || { echo "$failures failed"; exit 1; }
