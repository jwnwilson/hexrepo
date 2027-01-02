#!/bin/bash
# Starts the image as locked down as on the cluster, and checks what it needs.
# Uses made-up keys and sends nothing to Claude or GitHub.
set -euo pipefail

IMAGE=${1:?Name the image}
NAME=pi-roam-check-$$
SANDBOX=$NAME-sandbox
PUBLISHER=$NAME-github
NO_CONTAINERS=$NAME-docker
WHISPER=$NAME-whisper
HOOKS=$NAME-hooks
HOOKS_USER=65532
VOLUMES=("$NAME-home" "$NAME-ssh" "$NAME-socket" "$NAME-model")

OWNER=owner@example.com
key=$(mktemp -d)
made_up=$(mktemp -d)
code=$(mktemp -d)
echo "$OWNER" > "$key/OWNER_EMAIL"
chmod -R a+rX "$key"

cleanup() {
  local status=$? name
  if ((status != 0)); then # GitHub Actions leaves nothing else to look at
    for name in "$SANDBOX" "$PUBLISHER" "$WHISPER"; do
      docker inspect "$name" > /dev/null 2>&1 || continue
      echo "--- The log of $name:" >&2
      docker logs "$name" >&2 || true
    done
  fi
  docker rm -f "$NAME" "$SANDBOX" "$PUBLISHER" "$NO_CONTAINERS" "$HOOKS" \
    "$WHISPER" > /dev/null 2>&1 || true
  docker network rm "$NAME-inside" > /dev/null 2>&1 || true
  docker volume rm -f "${VOLUMES[@]}" > /dev/null 2>&1 || true
  rm -rf "$key" "$made_up" "$code"
}
trap cleanup EXIT

# Our plugin and the task rules aren't in the image. Each folder is as Kubernetes makes it
# from a config map: links to files in "..data", itself a link that an update replaces
kubectl kustomize --load-restrictor LoadRestrictionsNone "$(dirname "$0")/../infra/app/code" |
  uv run --frozen --project "$(dirname "$0")/.." python -c '
import pathlib, sys, yaml
for item in yaml.safe_load_all(sys.stdin):
    folder = pathlib.Path(sys.argv[1], item["metadata"]["name"])
    (folder / "..1").mkdir(parents=True)
    (folder / "..data").symlink_to("..1")
    for name, text in item["data"].items():
        (folder / "..1" / name).write_text(text)
        (folder / name).symlink_to(f"..data/{name}")
' "$code"
chmod -R a+rX "$code"
rules=/opt/harness-helper/src/harness_helper
inside() { docker exec "$NAME" sh -c "$1"; }

docker run -d --name "$NAME" --platform linux/amd64 --read-only --cap-drop ALL \
  --security-opt no-new-privileges --tmpfs /tmp \
  --tmpfs /home/pi:uid=10001,gid=10001,mode=0700,exec \
  -v "$key:/etc/roam-key:ro" \
  -v "$code/agent-tasks:/opt/pi-plugins/agent-tasks/src:ro" \
  -v "$code/rules-domain:$rules/domain:ro" -v "$code/rules-adaptor:$rules/adaptor:ro" \
  -v "$code/rules-interactor:$rules/interactor:ro" \
  "$IMAGE" pi-roam server --host 0.0.0.0 --port 8799 --public-host pi.example.com > /dev/null
for _ in {1..45}; do
  inside "curl -fs -o /dev/null http://127.0.0.1:8799/healthz" 2> /dev/null && break
  sleep 1
done

report() { # description, command and its arguments
  if "${@:2}" > /dev/null 2>&1; then
    echo "ok    $1"
  else
    echo "FAIL  $1" >&2
    exit 1
  fi
}
check() { report "$1" inside "$2"; } # description, script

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
  "pi-roam plugin list | grep -E 'superdao.automations +required'"
check "loads the Usage plugin" \
  "pi-roam plugin list | grep -E 'rcarmo.usage +required'"
check "loads the Goals plugin" \
  "pi-roam plugin list | grep -E 'rcarmo.goals +required'"
check "loads the Images plugin" \
  "pi-roam plugin list | grep -E 'rcarmo.images +required'"
check "loads the Plan plugin" \
  "pi-roam plugin list | grep -E 'rcarmo.plan +required'"
# Every plugin in the image, but not Pi Roam's own
check "explains every plugin in its guide" \
  "names=\$(find /opt/pi-plugins -name plugin.json -not -path '*/node_modules/*' -exec jq -r .name {} +) &&
    test -n \"\$names\" && for name in \$names; do
      grep -qF \"name: \\\"\$name\\\"\" /opt/pi-plugins/agent-tasks/src/guide-plugins.tsx || exit 1
    done"
# As the plugin runs it, so with its packages, and as locked down as here
check "changes an image" "node --input-type=module -e '
  import { codecRunner } from \"/opt/pi-plugins/rcarmo/plugins/images/run-codec.ts\";
  const svg = Buffer.from(\"<svg xmlns=\\\"http://www.w3.org/2000/svg\\\" width=\\\"4\\\" height=\\\"2\\\"/>\");
  const job = { action: \"process\", input: \"svg\", format: \"png\", operation: { action: \"svg_render\", width: 8 } };
  const { width } = await codecRunner(\"/opt/pi-plugins/rcarmo/plugins/images\")(job, svg);
  if (width !== 8) process.exit(1);
'"
check "loads the Whiteboard plugin" \
  "pi-roam plugin list | grep -E 'yassimba.whiteboard +required'"
# Its script is a file that the plugin brings, named after its contents
check "serves Excalidraw itself" \
  "path=\$(grep -o '/x/yassimba[^\"]*' /opt/pi-plugins/whiteboard/vendor/address.ts) &&
    curl -fs --compressed -H 'Host: pi.example.com' http://127.0.0.1:8799\$path | grep -q 'excalidraw 0.18.1'"
check "loads the dictation plugin" \
  "pi-roam plugin list | grep -E 'andornaut.whisper-dictation +required'"
check "gives agents no tool to redirect the microphone" \
  "test ! -e /opt/pi-plugins/whisper-dictation/worker.ts"
check "refuses a webhook without its secret" \
  "curl -s -X POST -o /dev/null -w '%{http_code}' http://127.0.0.1:8799/x/superdao.automations/hook/none | grep -qx 401"
# The same filter as on the cluster, in front of this Pi Roam
nginx=$(sed -nE '/name: nginx$/,/newTag/s/^ *new(Name|Tag): //p' \
  "$(dirname "$0")/../infra/app/kustomization.yaml" | paste -s -d : -)
docker run -d --name "$HOOKS" --add-host "roam:$address" --read-only --cap-drop ALL \
  --security-opt no-new-privileges --user "$HOOKS_USER" --tmpfs "/tmp:uid=$HOOKS_USER" \
  -v "$(cd "$(dirname "$0")/../infra/app" && pwd)/hooks.conf:/etc/nginx/nginx.conf:ro" \
  "$nginx" > /dev/null
hooks=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$HOOKS")
through_the_filter() { # path, expected answer
  local answer
  answer=$(inside "curl -s -X POST --retry 5 --retry-connrefused -w ' %{http_code}' \
    -H 'Host: pi.example.com' -H 'X-Forwarded-Email: $OWNER' http://$hooks:8080$1")
  # shellcheck disable=SC2053 # A pattern
  [[ $answer == $2 ]]
}
# In the plugin's own words, so the call reached it
report "gets webhooks through the filter" \
  through_the_filter /x/superdao.automations/hook/none '*unauthorized* 401'
report "signs nobody in through the filter" \
  through_the_filter /_pi-roam/sign-in/auth0/ '* 404'
check "can run the task rules" \
  "PYTHONPATH=/opt/harness-helper/src /opt/harness-helper/.venv/bin/python -c 'import harness_helper.interactor.pi_roam'"
check "says when Notion isn't set up" \
  "notion-tasks check 2>&1 | grep -q 'No Notion settings'"
check "says on the board when Notion isn't set up" \
  "echo '{\"do\": \"list\"}' | notion-tasks board | grep -q \"Notion isn't set up on this server\""
check "switches Notion tasks on and off" \
  "on=\$HOME/.local/state/agent-tasks/on; notion-tasks resume && test -f \$on && notion-tasks pause && test ! -e \$on"
# Not the folders above, which Kubernetes owns: tests/test_live_code.py checks those
check "keeps the other plugins and settings from the agent" \
  "for path in /opt /etc/pi /usr/local/bin/notion-tasks; do test -z \"\$(find \$path \( -path /opt/pi-plugins/agent-tasks/src -o -path '$rules/*' \) -prune -o \( ! -user root -o -type f -perm /022 -o -type d -perm /022 \) -print)\" || exit 1; done"
check "uses the GitHub token for git" "git config --system credential.https://github.com.helper"
check "refuses the agent as the owner" "$sign_in -o /dev/null -w '%{http_code}' | grep -qx 403"
report "signs in the owner after the login" login_signs_in
check "holds no SSH host key" "! ls /etc/ssh/ssh_host_*"
check "keeps a sandbox's commands off its own PATH" \
  "! command -v open-pr && ! bash -lc 'command -v open-pr'"

# As scripts/update-code.sh does, which relies on what the list says
send_plugin() { # number, line to add
  local folder=$code/agent-tasks
  cp -R "$folder/..1" "$folder/..$1"
  echo "$2" >> "$folder/..$1/server.ts"
  chmod -R a+rX "$folder/..$1"
  # Inside the container, which sees the change as on the cluster
  ln -s "..$1" "$folder/..new" && python3 -c 'import os, sys; os.replace(*sys.argv[1:])' "$folder/..new" "$folder/..data"
}
update_plugin() { # number, line to add, expected answer
  local server line
  server=$(inside "pgrep -o -f 'pi-roam server'")
  send_plugin "$1" "$2"
  inside "pi-roam apply" || true
  line=$(inside "pi-roam plugin list | grep -F ' hexrepo.agent-tasks '")
  echo "$line"
  [[ "$line" =~ $3 && $(inside "pgrep -o -f 'pi-roam server'") == "$server" ]]
}
loaded='hexrepo.agent-tasks +required +[0-9.]+ *$'
report "loads a new plugin without a restart" update_plugin 2 'console.log("version 2");' "$loaded"
logs() { docker logs "$NAME" 2>&1 | grep -F "$1"; }
report "runs the new plugin" logs "version 2"
report "says that a broken plugin failed" update_plugin 3 'this is not code' 'failed|changed'
report "stays up with a broken plugin" inside "curl -fs http://127.0.0.1:8799/healthz"
report "loads the old plugin again" update_plugin 4 'console.log("version 4");' "$loaded"

# A deploy that restarts Pi Roam too. Kubernetes starts a stopped container again
stops_with_a_broken_plugin() {
  local running
  send_plugin 5 'this is not code'
  docker restart "$NAME"
  for _ in {1..60}; do
    running=$(docker inspect -f '{{.State.Running}}' "$NAME") || return 1
    [[ "$running" != false ]] || return 0
    sleep 2
  done
  return 1
}
starts_again() {
  send_plugin 6 'console.log("version 6");'
  docker start "$NAME"
  for _ in {1..60}; do
    inside "curl -fs http://127.0.0.1:8799/healthz" && return
    sleep 2
  done
  return 1
}
report "doesn't start with a broken plugin" stops_with_a_broken_plugin
report "starts again once the old plugin is back" starts_again

# The same image as a sandbox, and as the publisher beside it
mkdir "$made_up/public"
for name in right wrong; do
  ssh-keygen -q -t ed25519 -N '' -C made-up -f "$made_up/$name"
done
cp "$made_up/right.pub" "$made_up/public/sandbox-0"
ssh-keygen -q -t rsa -b 2048 -m PEM -N '' -C made-up -f "$made_up/app-key"
chmod -R a+rX "$made_up/public" "$made_up/app-key"

locked_down() { # name, user, folders to write in, more arguments
  local folder folders=()
  for folder in $3; do
    folders+=(--tmpfs "$folder:uid=$2,gid=10001,mode=0770,exec")
  done
  docker run -d --name "$1" --platform linux/amd64 --read-only --cap-drop ALL \
    --security-opt no-new-privileges --tmpfs /tmp --user "$2:10001" \
    ${folders[@]+"${folders[@]}"} "${@:4}" > /dev/null
}
# On volumes, because its files must outlive a restart. It starts again when it
# ends, as on Kubernetes.
docker run --rm --platform linux/amd64 --user 0 -v "$NAME-ssh:/ssh" \
  -v "$NAME-socket:/socket" "$IMAGE" chown 10001:10001 /ssh /socket
locked_down "$SANDBOX" 10001 /run/sshd-config --restart always \
  --hostname sandbox-0 -p 127.0.0.1::2222 -e PREVIEW_DOMAIN=example.com \
  -v "$NAME-home:/home/pi" -v "$NAME-ssh:/var/lib/sandbox-ssh" \
  -v "$NAME-socket:/run/docker-agent" \
  -v "$made_up/public:/run/ssh-keys:ro" "$IMAGE" /opt/sandbox/bin/start

over_ssh() { # key, script
  local port # Docker chooses another one when the container starts again
  port=$(docker port "$SANDBOX" 2222 | cut -d : -f 2)
  ssh -F /dev/null -p "$port" -i "$made_up/$1" -o IdentitiesOnly=yes \
    -o IdentityAgent=none -o BatchMode=yes -o ConnectTimeout=5 \
    -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$made_up/known" \
    pi@127.0.0.1 "$2"
}
wait_for_ssh() {
  for _ in {1..30}; do
    over_ssh right true 2> /dev/null && return
    sleep 1
  done
  return 1
}
wait_for_ssh || true # The first check below says so
lets_in() { [[ $(over_ssh right 'id -u') == 10001 ]]; }
refuses_others() { [[ $(over_ssh wrong true 2>&1) == *"Permission denied"* ]]; }

report "is a sandbox that its own key opens" lets_in
report "refuses other keys to a sandbox" refuses_others
# shellcheck disable=SC2016 # The sandbox expands it
tools='for tool in open-pr git node docker uv; do command -v $tool || exit 1; done'
report "has a sandbox's tools over SSH" over_ssh right "$tools"
# Pi Roam can start its programs through one, and /etc/profile sets PATH again
report "has them in a login shell too" over_ssh right "bash -lc '$tools'"
# shellcheck disable=SC2016 # The same
report "gives a sandbox no Claude key" over_ssh right \
  'test -z "${ANTHROPIC_API_KEY+set}" && test ! -e /etc/roam-key'

# shellcheck disable=SC2016 # The same
report "can show a preview at its own address" over_ssh right \
  'test "$SANDBOX_URLS" = https://sandbox-pi-1.example.com && node /opt/sandbox/sandbox.mjs list'

# The server trusts what a command here answers, and the agent owns the home folder
real_command() { # the agent's ~/.bashrc
  local answer code=0
  docker exec "$SANDBOX" bash -c 'mkdir -p ~/.ssh && echo "$1" > ~/.bashrc &&
    echo "touch ~/rc-ran" > ~/.ssh/rc' - "$1" || return 1
  answer=$(over_ssh right "/opt/sandbox/bin/open-pr --title x --body-file x" 2>&1) || code=$?
  [[ $code == 1 && $answer == "Run this inside your clone."* ]] &&
    docker exec "$SANDBOX" test ! -e /home/pi/rc-ran
}
report "runs the real command, whatever ~/.bashrc and ~/.ssh/rc say" real_command "exit 0"
report "runs it even if ~/.bashrc has a function with its name" \
  real_command "function /opt/sandbox/bin/open-pr { echo fooled; }"

# Stands in for Docker without any containers. Never this computer's own socket:
# `clean` removes every container that it finds.
locked_down "$NO_CONTAINERS" 10001 "" --network none \
  -v "$NAME-socket:/run/docker-agent" "$IMAGE" python3 -c '
import http.server, socketserver
class Docker(http.server.BaseHTTPRequestHandler):
    address_string = lambda self: "sandbox"
    def do_GET(self):
        # Containers are a list, and the answers about volumes and networks are objects
        body = b"[]" if "/containers" in self.path else b"{}"
        self.send_response(200)
        self.send_header("Api-Version", "1.44")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
    do_HEAD = do_POST = do_GET
socketserver.UnixStreamServer("/run/docker-agent/docker.sock", Docker).serve_forever()'

# Where a job is at work, a restart must move nothing
keeps_a_job() {
  docker exec "$SANDBOX" sh -c 'echo mine > ~/at-work' &&
    docker restart "$SANDBOX" > /dev/null && wait_for_ssh &&
    over_ssh right 'grep -qx mine ~/at-work && test ! -e ~/.set-aside &&
      /opt/sandbox/bin/clean --check'
}
report "keeps a job's files when it restarts" keeps_a_job

# The files that a job leaves, some of which would run or instruct the next one
comes_back_clean() {
  local restarts files day
  docker exec "$SANDBOX" timeout 30 sh -c \
    'until test -S /run/docker-agent/docker.sock; do sleep 1; done' || return 1
  # shellcheck disable=SC2016 # The sandbox expands it
  docker exec "$SANDBOX" bash -c 'cd && mkdir -p work .cache bin .docker &&
    echo mine > work/new && echo kept > .cache/kept && echo obey > .config/pi/AGENTS.md &&
    echo "function /opt/sandbox/bin/clean { echo fooled; }; exit 0" > .bashrc &&
    echo "import os; os._exit(0)" > subprocess.py && mkfifo pipe &&
    ln -s /opt/sandbox link && mkdir /tmp/job && echo too > /tmp/job/file &&
    { setsid nohup sleep 1000 > /dev/null 2>&1 & }' || return 1
  day=$(date -u +%F)
  # Something can still leave a file between the answer and the restart
  over_ssh right "/opt/sandbox/bin/clean check-1 && echo late > ~/work &&
    ! /opt/sandbox/bin/clean --check" || return 1
  for _ in {1..30}; do
    restarts=$(docker inspect -f '{{.RestartCount}}' "$SANDBOX")
    ((restarts == 0)) || break
    sleep 1
  done
  ((restarts == 1)) && wait_for_ssh || return 1
  files=$(over_ssh right "cd && find . -path ./.set-aside -prune -o ! -type d -print | sort &&
    cat .set-aside/*-check-1/{work/new,tmp/job/file,later/work,at-work} &&
    /opt/sandbox/bin/clean --check &&
    cmp .config/pi/AGENTS.md /opt/sandbox/AGENTS.md &&
    ls -A .set-aside && ! pgrep -x sleep") || return 1
  [[ $files == "$(printf '%s\n' ./.cache/kept ./.config/pi/AGENTS.md mine too late mine "$day-check-1")" ]]
}
report "comes back clean, with the job's files set aside" comes_back_clean

# Without a network, so that the made-up key goes nowhere
locked_down "$PUBLISHER" 10002 "/run/open-pr /run/harness /data" --network none \
  -v "$made_up/app-key:/etc/harness/github-app.pem:ro" \
  -e GITHUB_APP_ID=1 -e GITHUB_APP_INSTALLATION_ID=1 -e GITHUB_REPOSITORY=owner/name \
  -e PYTHONPATH=/opt/sandbox-github/src "$IMAGE" \
  /opt/sandbox-github/.venv/bin/python -m sandbox_github.interactor.server
has_socket() {
  docker exec "$PUBLISHER" \
    timeout 30 sh -c 'until test -S /run/open-pr/socket; do sleep 1; done'
}
report "starts the publisher" has_socket

# Whisper as on the cluster, with the model from this image and no way out
here=$(cd "$(dirname "$0")/.." && pwd)
whisper_image=$(grep -A 2 'name: wyoming-whisper' "$here/infra/app/kustomization.yaml" |
  awk '/newName:/ { name = $2 } /newTag:/ { print name ":" $2 }')
whisper_args=()
while IFS= read -r arg; do whisper_args+=("$arg"); done < <(
  sed -n '/^          args:/,/^          ports:/s/^            - //p' "$here/infra/app/whisper.yaml" |
    sed 's/^"\(.*\)"$/\1/'
)
docker run --rm --platform linux/amd64 --user 0 -v "$NAME-model:/model" "$IMAGE" \
  chown 10001:10001 /model
docker run --rm --platform linux/amd64 --user 10001:10001 -v "$NAME-model:/model" \
  "$IMAGE" cp -r /opt/whisper-model/. /model/
docker network create --internal "$NAME-inside" > /dev/null
docker run -d --name "$WHISPER" --platform linux/amd64 --read-only --cap-drop ALL \
  --security-opt no-new-privileges --user 10001:10001 --network "$NAME-inside" \
  --tmpfs /tmp --tmpfs /data:uid=10001 -v "$NAME-model:/model:ro" \
  "$whisper_image" "${whisper_args[@]}" > /dev/null

hears() { # file in tests/fixtures or made up
  docker run --rm --platform linux/amd64 --network "$NAME-inside" \
    -v "$here/tests:/tests:ro" -v "$made_up:/made-up:ro" "$IMAGE" \
    python3 /tests/transcribe.py "$WHISPER" 10300 "$1"
}
understands_speech() {
  local heard
  for _ in {1..60}; do # It only listens once it has loaded the model
    heard=$(hears /tests/fixtures/lamp.wav 2> /dev/null) && break
    sleep 2
  done
  grep -qi "living room lamp" <<< "$heard"
}
hears_nothing_in_silence() {
  python3 -c '
import sys, wave
with wave.open(sys.argv[1], "wb") as sound:
    sound.setparams((1, 2, 16000, 0, "NONE", ""))
    sound.writeframes(bytes(5 * 2 * 16000))' "$made_up/silence.wav" || return 1
  chmod a+rx "$made_up"
  local heard
  heard=$(hears /made-up/silence.wav) && [[ -z $(head -n 1 <<< "$heard") ]]
}
logs_nothing_that_was_said() {
  local log
  log=$(docker logs "$WHISPER" 2>&1) && [[ -n $log ]] && ! grep -qi "living room" <<< "$log"
}
report "understands speech without the internet" understands_speech
report "hears nothing in silence" hears_nothing_in_silence
report "logs nothing that was said" logs_nothing_that_was_said
