#!/bin/bash
# Builds a small cluster from empty machines in Docker with the real playbook, and
# checks it. Touches no real node. Needs about 3 GB of memory and 5 minutes.
# shellcheck disable=SC2016 # The machines expand what is in single quotes
set -euo pipefail

cd "$(dirname "$0")/../infra/nodes"
name=nodes-check-$$
work=$(mktemp -d)
STEP_LIMIT=720 # Seconds. Longer than the playbook gives one node to join
export ANSIBLE_HOST_KEY_CHECKING=False ANSIBLE_SSH_COMMON_ARGS="-o UserKnownHostsFile=/dev/null"

step=""
cleanup() {
  stop_step
  docker ps -aq --filter "name=^$name-" | xargs -r docker rm -fv > /dev/null
  docker network rm "$name" > /dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

# Each step gets a process group of its own, so that all of it can be stopped
stop_step() {
  [[ -n $step ]] && kill -0 "$step" 2> /dev/null || return 0
  kill -- "-$step" 2> /dev/null || true
  sleep 2
  kill -9 -- "-$step" 2> /dev/null || true
}
report() { # description, command...
  set -m
  "${@:2}" > "$work/log" 2>&1 < /dev/null &
  set +m
  step=$!
  local end=$((SECONDS + STEP_LIMIT))
  while kill -0 "$step" 2> /dev/null && ((SECONDS < end)); do sleep 1; done
  # Without this, a stuck step ends with no log
  if kill -0 "$step" 2> /dev/null; then
    stop_step
    echo "Stopped after $STEP_LIMIT seconds" >> "$work/log"
  fi
  if wait "$step"; then echo "ok    $1"; else
    echo "FAIL  $1" >&2
    tail -40 "$work/log" >&2
    exit 1
  fi
}
# shellcheck disable=SC2120 # report passes the arguments
play() { "$ANSIBLE_PLAYBOOK" -i "$work/inventory.yaml" -e kubeconfig="$work/login.yaml" \
  -e '{"boot_time_command": "systemctl show --value -p UserspaceTimestampMonotonic"}' playbook.yaml "$@"; }
on() { docker exec "$name-$1" "${@:2}"; }

ANSIBLE_PLAYBOOK=${ANSIBLE_PLAYBOOK:?Run it with make nodes-test}
ssh-keygen -qt ed25519 -N '' -f "$work/key"
docker build -q -t nodes-check test > /dev/null
docker network create "$name" > /dev/null
# Again, with the same range written out: only then can machines have fixed addresses.
# Without those, two that restart together can swap, and the worker joins itself
range=$(docker network inspect -f '{{(index .IPAM.Config 0).Subnet}}' "$name")
docker network rm "$name" > /dev/null
docker network create --subnet "$range" "$name" > /dev/null
address() { python3 -c 'import ipaddress, sys; print(ipaddress.ip_network(sys.argv[1])[int(sys.argv[2])])' "$range" "$1"; }

{
  echo "cluster:"
  echo "  vars: {ansible_user: pi, ansible_host: 127.0.0.1, ansible_ssh_private_key_file: $work/key}"
  echo "  children:"
} > "$work/inventory.yaml"
free_port() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
machine() { # name, last part of its address, inventory settings
  local port
  port=$(free_port) # A port that Docker picks would change when the machine restarts
  docker run -d --privileged --cgroupns private --restart always --network "$name" --ip "$(address "$2")" \
    --name "$name-$1" --hostname "$1" --tmpfs /run --tmpfs /tmp \
    -v /lib/modules:/lib/modules:ro -p "127.0.0.1:$port:22" nodes-check > /dev/null
  docker exec -i "$name-$1" sh -c 'install -d -o pi -m 700 /home/pi/.ssh &&
    cat > /home/pi/.ssh/authorized_keys && chown pi /home/pi/.ssh/authorized_keys' < "$work/key.pub"
  echo "        $1: {ansible_port: $port, node_address: $(address "$2"), $3}" >> "$work/inventory.yaml"
}
printf '    control_plane:\n      hosts:\n' >> "$work/inventory.yaml"
machine master 2 'node_taints: ["node-role.kubernetes.io/control-plane:NoSchedule"], cable_and_wifi: true, restart_every_night: true'
printf '    workers:\n      hosts:\n' >> "$work/inventory.yaml"
machine worker 3 'node_labels: [dedicated=inference, node-type=llm-api], node_taints: ["dedicated=inference:NoSchedule"]'

for machine in master worker; do
  report "$machine starts" sh -c "for _ in \$(seq 60); do docker exec $name-$machine systemctl is-active ssh && exit; sleep 1; done; exit 1"
done

# A cluster set up by hand, like the first one
on worker touch /usr/local/bin/k3s
# shellcheck disable=SC2119
refuses() { ! play && grep -q "already runs K3s" "$work/log"; }
report "refuses a node that already has K3s" refuses
report "and leaves every other node alone" on master sh -c '! grep -q cgroup /boot/firmware/cmdline.txt'
on worker rm /usr/local/bin/k3s

report "a dry run works on an empty machine" play --check --diff
report "and changes nothing" on master sh -c '! ls /etc/rancher'
# shellcheck disable=SC2119
cut_short() { ! play -e k3s_install_limit=1 && grep -q '"rc": 124' "$work/log"; }
report "stops an install that takes too long" cut_short
report "the playbook runs, and finishes that install" play
kubectl() { on master k3s kubectl "$@"; }
node() { [[ "$(kubectl get node "$1" -o jsonpath="$2")" == *"$3"* ]]; }
report "the control plane keeps other apps away" node master '{.spec.taints[*].key}' node-role.kubernetes.io/control-plane
report "the worker has its labels" node worker '{.metadata.labels.dedicated} {.metadata.labels.node-type}' 'inference llm-api'
report "the worker has its taint" node worker '{.spec.taints[*].key}={.spec.taints[*].value}:{.spec.taints[*].effect}' dedicated=inference:NoSchedule
report "the bundled Traefik is off" sh -c "! docker exec $name-master k3s kubectl get helmchart -n kube-system traefik"
report "boot settings stay on one line" on master sh -c '[ "$(cat /boot/firmware/cmdline.txt)" = "console=tty1 rootwait quiet cgroup_memory=1 cgroup_enable=memory" ]'
report "only the control plane restarts every night" sh -c "docker exec $name-master grep -q '^0 4 .*reboot' /etc/cron.d/nightly-restart && ! docker exec $name-worker test -e /etc/cron.d/nightly-restart"
report "others can't read the key that lets a node join" on worker sh -c '[ "$(stat -c %a /etc/rancher/k3s/config.yaml)" = 600 ]'
report "the login is saved for you alone" sh -c "ls -l '$work/login.yaml' | grep -q '^-rw-------'"
report "and points at the control plane" grep -q "server: https://$(address 2):6443" "$work/login.yaml"

# As if the installer stopped just before it enabled K3s
on worker sh -c 'systemctl disable --now k3s-agent && rm /etc/systemd/system/k3s-agent.service' > /dev/null 2>&1
repairs() { play && on worker systemctl is-active k3s-agent; }
report "repairs an install that was cut short" repairs
# And just after, before K3s had started
on worker systemctl stop k3s-agent
report "starts K3s if the install stopped before that" repairs
# shellcheck disable=SC2119
again() { play && ! grep -E 'changed=[1-9]' "$work/log"; }
report "running it again changes nothing" again
