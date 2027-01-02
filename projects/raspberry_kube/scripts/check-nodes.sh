#!/bin/bash
# Builds a small cluster from empty machines in Docker with the real playbook, and
# checks it. "home" is a control plane and a worker. "rented" is one server with a
# public address and its firewall. Touches no real node. Each needs about 3 GB of
# memory and 5 minutes, and both can run at once.
# Usage: check-nodes.sh home | rented
# shellcheck disable=SC2016,SC2329 # The machines expand what is in single quotes, and
# report calls the functions
set -euo pipefail

cd "$(dirname "$0")/../infra/nodes"
kind=${1:-}
if [[ $kind != home && $kind != rented ]]; then
  echo "Usage: check-nodes.sh home | rented" >&2
  exit 2
fi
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
inventory=$work/inventory.yaml
play() { "$ANSIBLE_PLAYBOOK" -i "$inventory" -e kubeconfig="$work/login.yaml" \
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

start_inventory() {
  echo "cluster:"
  echo "  vars: {ansible_user: pi, ansible_host: 127.0.0.1, ansible_ssh_private_key_file: $work/key}"
  echo "  children:"
  printf '    control_plane:\n      hosts:\n'
}
start_inventory > "$inventory"
free_port() { python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
machine() { # name, last part of its address, inventory settings
  local port
  port=$(free_port) # A port that Docker picks would change when the machine restarts
  docker run -d --privileged --cgroupns private --restart always --network "$name" --ip "$(address "$2")" \
    --name "$name-$1" --hostname "$1" --tmpfs /run --tmpfs /tmp \
    -v /lib/modules:/lib/modules:ro -p "127.0.0.1:$port:22" nodes-check > /dev/null
  docker exec -i "$name-$1" sh -c 'install -d -o pi -m 700 /home/pi/.ssh &&
    cat > /home/pi/.ssh/authorized_keys && chown pi /home/pi/.ssh/authorized_keys' < "$work/key.pub"
  echo "        $1: {ansible_port: $port, node_address: $(address "$2"), $3}" >> "$inventory"
}
starts() { report "$1 starts" sh -c "for _ in \$(seq 60); do docker exec $name-$1 systemctl is-active ssh && exit; sleep 1; done; exit 1"; }

if [[ $kind == rented ]]; then
  machine rented 4 ""
  printf '    workers: {hosts: {}}\n' >> "$inventory"
  # Another machine on the internet
  docker run -d --network "$name" --name "$name-visitor" nodes-check sleep infinity > /dev/null
  starts rented
  admin() { echo "{\"firewall_addresses\": [\"$1\"], \"agent_node\": \"rented\"}"; }
  report "a dry run works on an empty machine" play --check --diff -e "$(admin 192.0.2.1/32)"
  locked_out() { ! play -e "$(admin 192.0.2.1/32)" && ! on rented test -e /usr/local/bin/k3s; }
  report "a wrong address stops it before K3s is installed" locked_out
  opens_again() {
    for _ in {1..40}; do
      on rented nft list table inet agents_firewall || return 0
      sleep 2
    done
    return 1
  }
  report "and the server opens again by itself" opens_again
  # Docker passes this computer's connections on from the first address
  mine=$(admin "$(address 1)/32")
  report "with the right one, the cluster installs" play -e "$mine"
  # DNS for pods only becomes ready once it can reach the Kubernetes API
  pods_work() {
    for _ in {1..60}; do # K3s makes it a little after it starts
      on rented k3s kubectl get -n kube-system deployment/coredns && break
      sleep 2
    done
    on rented k3s kubectl rollout status -n kube-system deployment/coredns --timeout=3m
  }
  report "pods work behind the firewall" pods_work
  on rented sh -c 'for port in 80 8472; do setsid python3 -m http.server $port > /dev/null 2>&1 & done'
  visit() { on visitor curl -sk -o /dev/null -m 5 "$1://$(address 4):$2"; }
  refused() { # Nothing answers at all
    local port code
    for port in 22 6443 8472 10250; do
      code=0
      visit https "$port" || code=$?
      ((code == 28)) || { echo "Port $port: curl ended with $code"; return 1; }
    done
  }
  report "anybody can open a website" visit http 80
  report "but not SSH, the Kubernetes API, or what nodes use" refused
  on rented systemctl restart k3s # Kubernetes writes its own rules again
  report "also after K3s restarts" refused
  again_rented() { play -e "$mine" && ! grep -E 'changed=[1-9]' "$work/log"; }
  report "running it again changes nothing" again_rented
  still_closed() {
    ! play -e "$(admin 192.0.2.1/32)" || return 1
    for _ in {1..40}; do
      if grep -qF "$(address 1)" <<< "$(on rented nft list table inet agents_firewall)"; then
        refused
        return
      fi
      sleep 2
    done
    return 1
  }
  report "a wrong address later brings the last rules back" still_closed
  docker restart "$name-rented" > /dev/null
  starts rented
  report "the firewall is there after a restart" on rented systemctl is-active agents-firewall
  report "and refuses the same" refused
  exit
fi

machine master 2 'node_taints: ["node-role.kubernetes.io/control-plane:NoSchedule"], cable_and_wifi: true, restart_every_night: true'
printf '    workers:\n      hosts:\n' >> "$inventory"
machine worker 3 'node_labels: [dedicated=inference, node-type=llm-api], node_taints: ["dedicated=inference:NoSchedule"]'

starts master
starts worker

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
