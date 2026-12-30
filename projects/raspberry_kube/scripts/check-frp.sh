#!/bin/bash
# Runs both ends of the tunnel in Docker with the real settings, and checks that
# traffic gets through and strangers don't. Touches neither server nor cluster.
set -euo pipefail

cd "$(dirname "$0")/../infra/frp"
version=$(sed -n 's/^VERSION=//p' server/install.sh)
client=$(sed -n 's/^ *newTag: /ghcr.io\/fatedier\/frpc:/p' app/kustomization.yaml)
INGRESS=ingress-nginx-controller.default.svc.cluster.local
name=frp-check-$$
work=$(mktemp -d)

cleanup() {
  docker ps -aq --filter "name=^$name-" | xargs -r docker rm -f > /dev/null
  docker network rm "$name" > /dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

mkdir "$work"/{good,wrong-token,wrong-cert}
server/make-credentials.sh "$work/good"
server/make-credentials.sh "$work/wrong-cert"
cp "$work"/good/* "$work/wrong-token"
echo not-the-token > "$work/wrong-token/token"
cp "$work/good/token" "$work/wrong-cert/token"
chmod -R a+rX "$work" # The images don't run as you

docker network create "$name" > /dev/null
run() { docker run -d --network "$name" --name "$name-$1" "${@:2}" > /dev/null; }

# Stands in for ingress-nginx: says which port was reached
# shellcheck disable=SC2016 # The container expands it
run ingress --network-alias "$INGRESS" --entrypoint sh "$client" -c '
  for port in 80 443; do
    while :; do printf "HTTP/1.0 200 OK\r\n\r\nport $port" | nc -l -p $port > /dev/null; done &
  done; wait'
run server -v "$PWD/server:/config:ro" -v "$work/good:/credentials:ro" \
  -e CREDENTIALS_DIRECTORY=/credentials \
  "ghcr.io/fatedier/frps:v$version" -c /config/frps.toml

start_client() { # credentials folder
  run "$1" --read-only --cap-drop ALL --user 65532 -e FRP_SERVER="$name-server" \
    -v "$PWD/app/frpc.toml:/etc/frp/frpc.toml:ro" -v "$work/$1:/etc/frp-credentials:ro" \
    "$client" -c /etc/frp/frpc.toml
}
# The same command as the readiness probe in app/frpc.yaml
ready() {
  docker exec "$name-$1" sh -c \
    '[ "$(frpc status -c /etc/frp/frpc.toml | grep -c " running ")" = 2 ]' 2> /dev/null
}
fetch() { docker exec "$name-ingress" wget -qO- -T 5 "http://$name-server:$1/"; }
report() { # description, result
  if [[ $2 == ok ]]; then echo "ok    $1"; else echo "FAIL  $1" >&2; exit 1; fi
}

refused() { # credentials folder, expected reason in the log
  start_client "$1"
  for _ in {1..15}; do
    [[ $(docker logs "$name-$1" 2>&1) == *"$2"* ]] && ! ready "$1" && { echo ok; return; }
    sleep 1
  done
  docker logs "$name-$1" >&2
}
report "refuses a client with the wrong token" "$(refused wrong-token "token in login doesn't match")"
report "client refuses a server with the wrong certificate" "$(refused wrong-cert "certificate signed by unknown authority")"

start_client good
for _ in {1..15}; do ready good && break; sleep 1; done
ready good || docker logs "$name-good" >&2
report "client connects and reports ready" "$(ready good && echo ok)"
for port in 80 443; do
  report "port $port reaches the ingress" "$([[ $(fetch $port) == "port $port" ]] && echo ok)"
done

docker restart "$name-server" > /dev/null
for _ in {1..60}; do ready good && [[ $(fetch 443 2> /dev/null) == "port 443" ]] && break; sleep 1; done
report "reconnects after the server restarts" "$([[ $(fetch 443) == "port 443" ]] && echo ok)"
