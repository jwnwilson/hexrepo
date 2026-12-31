#!/bin/bash
# Sets up the server. deploy.sh runs it as root from the unpacked release.
# Safe to run again.
set -euo pipefail

CANVAS_VERSION=1.60.0
CLAUDE_CODE_VERSION=2.1.352
UV_VERSION=0.9.24
NODE_MAJOR=24
AGENT_UID=1100
BOARD_LOGIN_UID=65532
SWAP_SIZE=4G

RELEASE_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
HOST_DIR=$RELEASE_DIR/infra/host
UNIT_DIR=/etc/systemd/system

as_agent() {
  runuser -u agent -- env -C /home/agent HOME=/home/agent \
    PATH=/home/agent/.local/bin:/usr/bin:/bin \
    XDG_RUNTIME_DIR=/run/user/$AGENT_UID \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$AGENT_UID/bus "$@"
}

add_repository() { # name, key address, "address suite component"
  curl -fsSL "$2" -o "/etc/apt/keyrings/$1.asc"
  chmod 0644 "/etc/apt/keyrings/$1.asc"
  echo "deb [signed-by=/etc/apt/keyrings/$1.asc] $3" > "/etc/apt/sources.list.d/$1.list"
}

add_swap() {
  [[ -f /swapfile ]] && return
  fallocate -l "$SWAP_SIZE" /swapfile.new
  chmod 0600 /swapfile.new
  mkswap /swapfile.new > /dev/null
  mv /swapfile.new /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
  swapon /swapfile
}

install_packages() {
  local codename
  codename=$(sed -n 's/^VERSION_CODENAME=//p' /etc/os-release)
  export DEBIAN_FRONTEND=noninteractive
  # First-boot set-up and automatic updates also use apt
  cloud-init status --wait > /dev/null || true
  echo 'DPkg::Lock::Timeout "300";' > /etc/apt/apt.conf.d/90harness
  apt-get update -q
  apt-get install -qy ca-certificates curl
  install -d -m 0755 /etc/apt/keyrings
  add_repository docker https://download.docker.com/linux/ubuntu/gpg \
    "https://download.docker.com/linux/ubuntu $codename stable"
  add_repository nodesource https://deb.nodesource.com/gpgkey/nodesource.gpg.key \
    "https://deb.nodesource.com/node_$NODE_MAJOR.x nodistro main"
  apt-get update -q
  apt-get install -qy git gh nodejs unattended-upgrades \
    python3-cryptography python3-fastapi python3-httpx python3-jwt python3-uvicorn \
    docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin \
    docker-ce-rootless-extras dbus-user-session slirp4netns uidmap
}

install_secrets() {
  install -d -m 0700 -o root -g root /etc/harness
  # Left out of the release when Notion is not set up
  rm -f /etc/harness/notion.env
  install -m 0600 -o root -g root "$RELEASE_DIR"/secrets/* /etc/harness/
  # The login container reads this as its own user. /etc/harness stays closed.
  chmod 0644 /etc/harness/allowed-emails.txt
}

install_code() {
  install -d -m 0755 /opt/harness
  rm -rf /opt/harness/src /opt/harness/edge /opt/harness/apps
  cp -R "$RELEASE_DIR/src" /opt/harness/src
  cp -R "$RELEASE_DIR/infra/edge" /opt/harness/edge
  cp -R "$RELEASE_DIR/apps" /opt/harness/apps
  chmod -R u=rwX,go=rX /opt/harness
  install -m 0755 "$HOST_DIR/git-credential-harness" "$HOST_DIR/gh" /usr/local/bin/
  install -m 0644 "$HOST_DIR/gitconfig" /etc/gitconfig
  install -m 0644 "$HOST_DIR"/*.service "$HOST_DIR"/*.socket "$HOST_DIR"/*.timer \
    "$UNIT_DIR/"
}

install_agent_instructions() {
  # Written as the agent, because root would follow a link the agent left there
  # shellcheck disable=SC2016 # The agent's shell fills in $HOME
  as_agent sh -c 'mkdir -p "$HOME/.claude" && cat > "$HOME/.claude/CLAUDE.md"' \
    < "$RELEASE_DIR/infra/agent/CLAUDE.md" ||
    echo "Claude's instructions were not installed. Run the deploy again to retry." >&2
}

install_agent_tools() {
  # Rootless Docker needs this module, but cannot load it itself
  echo nf_tables > /etc/modules-load.d/harness.conf
  modprobe nf_tables
  loginctl enable-linger agent
  systemctl start "user@$AGENT_UID.service"
  as_agent dockerd-rootless-setuptool.sh install
  as_agent systemctl --user enable --now docker
  curl -fsSL "https://astral.sh/uv/$UV_VERSION/install.sh" | as_agent sh
  as_agent npm install --no-fund --no-audit --prefix /home/agent/canvas \
    "@openhands/agent-canvas@$CANVAS_VERSION"
  # OpenHands can run Claude Code as its agent, using the login saved here
  as_agent npm install --no-fund --no-audit --prefix /home/agent/claude \
    "@anthropic-ai/claude-code@$CLAUDE_CODE_VERSION"
}

# Neither starts without the Notion settings
start_task_board() {
  # systemd only gives a socket to a user with a name
  id board-login > /dev/null 2>&1 ||
    useradd --system --no-create-home --shell /usr/sbin/nologin --uid "$BOARD_LOGIN_UID" board-login
  # Both at once, or a request in between would start the service again, and
  # systemd won't start a socket whose service runs
  systemctl stop task-board.socket task-board.service
  systemctl enable --now task-board.socket
}

install_apps() {
  local apps=(chat-extras)
  if [[ -f /etc/harness/notion.env ]]; then apps+=(task-board); fi
  systemd-run --quiet --pipe --wait -p EnvironmentFile=/etc/harness/canvas.env \
    -E PYTHONPATH=/opt/harness/src /usr/bin/python3 -m harness.canvas_app "${apps[@]}" ||
    echo "The chat extras or the task board page were not installed. Run the deploy again to retry." >&2
}

# The harness helper's name before 2027. Both at once would start tasks twice
remove_notion_station() {
  local unit
  for unit in notion-station.timer notion-station.service; do
    [[ -f "$UNIT_DIR/$unit" ]] || continue
    systemctl disable --now "$unit"
    rm "$UNIT_DIR/$unit"
  done
  systemctl daemon-reload
}

start_services() {
  systemctl daemon-reload
  systemctl enable --now github-token.timer
  systemctl enable agent-canvas.service
  systemctl restart agent-canvas.service
  start_task_board ||
    echo "The task board did not start. Run the deploy again to retry." >&2
  # Recreated each time, so a changed email list always takes effect
  docker compose --env-file /etc/harness/edge.env -f /opt/harness/edge/compose.yaml \
    up -d --quiet-pull --force-recreate --remove-orphans
  # Takes no new tasks until "make notion-resume"
  remove_notion_station
  systemctl enable --now harness-helper.timer
  install_apps
  systemd-run --quiet --pipe --wait -p EnvironmentFile=/etc/harness/canvas.env \
    -E PYTHONPATH=/opt/harness/src /usr/bin/python3 -m harness.weekly_review --day monday ||
    echo "The weekly skills review was not scheduled. Run the deploy again to retry." >&2
  # Last, so that a GitHub problem cannot stop the rest from starting
  systemctl start github-token.service
}

add_swap
install_packages
install_secrets
install_code
install_agent_tools
install_agent_instructions
start_services
echo "Installed."
