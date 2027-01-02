# Pi Roam and the tools its agent needs. Public, so it holds no secrets.
# Build with `make image`, which starts from projects/ and adds the skill's folder
FROM node:26-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e
RUN apt-get update \
  && apt-get install -y --no-install-recommends \
    ca-certificates curl docker-buildx docker-cli docker-compose gh git jq make \
    openssh-client openssh-server procps python3 ripgrep tini \
  && rm -f /etc/ssh/ssh_host_* \
  && rm -rf /var/lib/apt/lists/*
RUN npm install -g @earendil-works/pi-roam@1.12.0 \
  && npm cache clean --force
COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /uvx /usr/local/bin/

# Git and gh read the agent's one-hour GitHub token each time they run
COPY --chmod=755 openhands/infra/host/gh openhands/infra/host/git-credential-harness /usr/local/bin/
COPY --chmod=644 openhands/infra/host/gitconfig /etc/gitconfig
# Where Pi Roam finds the Claude key. The key itself is only on the cluster.
# The folders come first, or they would get the files' mode and nobody could open them.
RUN mkdir -p /etc/pi /opt/whisper-model
COPY --chmod=644 pi_roam/image/models.json /etc/pi/models.json

# What Whisper knows about speech. Its pod copies it from here, because it can't
# reach the internet. Pi Roam doesn't use it.
ADD --chmod=644 --checksum=sha256:666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae https://huggingface.co/Systran/faster-whisper-small.en/resolve/d1d751a5f8271d482d14ca55d9e2deeebbae577f/config.json /opt/whisper-model/
ADD --chmod=644 --checksum=sha256:62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a https://huggingface.co/Systran/faster-whisper-small.en/resolve/d1d751a5f8271d482d14ca55d9e2deeebbae577f/model.bin /opt/whisper-model/
ADD --chmod=644 --checksum=sha256:929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df https://huggingface.co/Systran/faster-whisper-small.en/resolve/d1d751a5f8271d482d14ca55d9e2deeebbae577f/tokenizer.json /opt/whisper-model/
ADD --chmod=644 --checksum=sha256:ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf https://huggingface.co/Systran/faster-whisper-small.en/resolve/d1d751a5f8271d482d14ca55d9e2deeebbae577f/vocabulary.txt /opt/whisper-model/

# The Notion tasks: the rules, which OpenHands shares, and the plugin that runs
# them. All root's, so the agent can't change them.
COPY pi_roam/pyproject.toml pi_roam/uv.lock /opt/harness-helper/
RUN uv sync --frozen --no-dev --no-cache --no-python-downloads \
  --python /usr/bin/python3 --project /opt/harness-helper \
  && rm /opt/harness-helper/.venv/.lock
COPY openhands/src/harness_helper /opt/harness-helper/src/harness_helper
COPY --chmod=755 pi_roam/image/notion-tasks /usr/local/bin/
RUN mkdir -p /opt/pi-plugins/agent-tasks
COPY --chmod=644 \
  pi_roam/plugin/automation-gate.ts \
  pi_roam/plugin/board.module.css pi_roam/plugin/board.tsx \
  pi_roam/plugin/commands.ts pi_roam/plugin/contract.ts \
  pi_roam/plugin/fork.module.css pi_roam/plugin/fork.tsx \
  pi_roam/plugin/forks.ts pi_roam/plugin/goal-gate.ts \
  pi_roam/plugin/guide.module.css pi_roam/plugin/guide.tsx \
  pi_roam/plugin/guide-plugins.tsx pi_roam/plugin/history.ts \
  pi_roam/plugin/inbox.ts pi_roam/plugin/manager.ts pi_roam/plugin/messages.ts \
  pi_roam/plugin/names.ts pi_roam/plugin/notice.tsx pi_roam/plugin/occupancy.ts \
  pi_roam/plugin/package.json pi_roam/plugin/pass.ts pi_roam/plugin/plugin.json \
  pi_roam/plugin/plugin.ts pi_roam/plugin/program.ts \
  pi_roam/plugin/rail-plugins.module.css pi_roam/plugin/rail-plugins.tsx \
  pi_roam/plugin/sandbox-gate.ts pi_roam/plugin/sandbox-keeper.ts \
  pi_roam/plugin/sandbox-list.module.css \
  pi_roam/plugin/sandbox-list.tsx pi_roam/plugin/sandbox-pool.tsx pi_roam/plugin/sandbox-sight.ts \
  pi_roam/plugin/sandboxes.ts pi_roam/plugin/server.ts \
  pi_roam/plugin/session-runs.ts \
  pi_roam/plugin/sessions.ts pi_roam/plugin/sign-in.ts \
  pi_roam/plugin/sign-in-page.ts pi_roam/plugin/store.ts \
  pi_roam/plugin/styles.ts \
  pi_roam/plugin/usage-breakdown.module.css pi_roam/plugin/usage-breakdown.ts \
  pi_roam/plugin/usage-breakdown.tsx pi_roam/plugin/usage-charts.tsx \
  pi_roam/plugin/usage-groups.ts pi_roam/plugin/usage-ledger.ts \
  pi_roam/plugin/usage-report.ts pi_roam/plugin/usage-server.ts \
  pi_roam/plugin/usage-store.ts pi_roam/plugin/usage.tsx \
  pi_roam/plugin/web.tsx pi_roam/plugin/worker.ts \
  /opt/pi-plugins/agent-tasks/
# The board's page, which OpenHands shares too
COPY --chmod=644 openhands/apps/task-board/extension.js \
  /opt/pi-plugins/agent-tasks/board-page.js
# Schedules and webhooks, by T3 Labs. It has all of Pi Roam's access, so read what
# changed before you raise the commit. Root's too, like the plugin above. No install
# scripts, because none are needed.
ADD https://github.com/T3-Venture-Labs-Limited/pi-roam-plugins.git#908adc502d54bd1f9b00f56f9bd892443086f837:automations \
  /opt/pi-plugins/automations
RUN npm ci --prefix /opt/pi-plugins/automations --omit=dev --omit=peer --ignore-scripts \
    --no-audit --no-fund \
  && npm cache clean --force
# Excalidraw boards, by Yassimba. The same care as with Automations. It brings its own
# copy of Excalidraw and needs no packages.
ADD https://github.com/Yassimba/loom.git#6802e1e2706bfad42f57b4b0499db8bf2f2667dc:extensions/whiteboard \
  /opt/pi-plugins/whiteboard
# Usage, Goals, Images and Plan, by Rui Carmo. The same care as with Automations. Images
# and Plan need the packages in package.json, which also lists the plugins. They come first,
# because npm would also want the packages for the plugins' own tests. The folder is made
# before that, or it would get the files' mode and nobody could open it.
RUN mkdir -p /opt/pi-plugins/rcarmo
COPY --chmod=644 pi_roam/image/rcarmo/package.json pi_roam/image/rcarmo/package-lock.json \
  /opt/pi-plugins/rcarmo/
RUN npm ci --prefix /opt/pi-plugins/rcarmo --ignore-scripts --no-audit --no-fund \
  && npm cache clean --force
# Only these of the repository's plugins, in the same folders, because they import
# ../../shared. Raise all the commits together.
ADD https://github.com/rcarmo/pi-roam-plugins.git#ffeb89ec3a5ef16573b847edb6c258ffad673031:plugins/usage \
  /opt/pi-plugins/rcarmo/plugins/usage
ADD https://github.com/rcarmo/pi-roam-plugins.git#ffeb89ec3a5ef16573b847edb6c258ffad673031:plugins/goals \
  /opt/pi-plugins/rcarmo/plugins/goals
ADD https://github.com/rcarmo/pi-roam-plugins.git#ffeb89ec3a5ef16573b847edb6c258ffad673031:plugins/images \
  /opt/pi-plugins/rcarmo/plugins/images
ADD https://github.com/rcarmo/pi-roam-plugins.git#ffeb89ec3a5ef16573b847edb6c258ffad673031:plugins/plan \
  /opt/pi-plugins/rcarmo/plugins/plan
ADD https://github.com/rcarmo/pi-roam-plugins.git#ffeb89ec3a5ef16573b847edb6c258ffad673031:shared \
  /opt/pi-plugins/rcarmo/shared
# Our Usage page draws that plugin's charts. Pi Roam builds them in only from our plugin's
# own packages, so they are there too, without the rest of the package.
RUN mkdir -p /opt/pi-plugins/agent-tasks/node_modules/rcarmo-plugins/plugins \
  && cd /opt/pi-plugins/rcarmo \
  && cp -R package.json shared /opt/pi-plugins/agent-tasks/node_modules/rcarmo-plugins/ \
  && cp -R plugins/usage /opt/pi-plugins/agent-tasks/node_modules/rcarmo-plugins/plugins/
# The dictation button, by somebody else too. It sends what you say to our Whisper.
# Without the tools that let an agent send it elsewhere, and with the icons that it
# needs, which are Pi Roam's own.
ADD https://github.com/andornaut/pi-roam-whisper-dictation.git#3afe2f06e1ca10863636ba2aa6c3daa4aa623283 \
  /opt/pi-plugins/whisper-dictation
RUN rm /opt/pi-plugins/whisper-dictation/worker.ts \
  && mkdir -p /opt/pi-plugins/whisper-dictation/node_modules/@earendil-works \
  && cp -r "$(npm root -g)/@earendil-works/pi-roam/node_modules/@earendil-works/elanor-icons-react" \
    /opt/pi-plugins/whisper-dictation/node_modules/@earendil-works/
COPY --chmod=644 pi_roam/image/pi.json /etc/pi/pi.json

# The same image is a friends' sandbox when it starts with /opt/sandbox/bin/start.
# Not on Pi Roam's own PATH.
COPY --chmod=755 pi_roam/image/sandbox/start pi_roam/image/sandbox/clean \
  pi_roam/sandbox/bin/open-pr /opt/sandbox/bin/
COPY --chmod=644 pi_roam/image/sandbox/AGENTS.md /opt/sandbox/
# Shows a preview, also of a repository that doesn't have hexrepo's skills
COPY --from=skill --chmod=644 sandbox.mjs /opt/sandbox/
COPY --chmod=644 pi_roam/image/sandbox/profile.sh /etc/profile.d/sandbox.sh
# What open-pr talks to. It runs beside a sandbox, in a container of its own.
COPY pi_roam/sandbox/pyproject.toml pi_roam/sandbox/uv.lock /opt/sandbox-github/
RUN uv sync --frozen --no-dev --no-cache --no-python-downloads \
  --python /usr/bin/python3 --project /opt/sandbox-github \
  && rm /opt/sandbox-github/.venv/.lock
COPY pi_roam/sandbox/src/sandbox_github /opt/sandbox-github/src/sandbox_github
COPY openhands/src/harness/__init__.py openhands/src/harness/github_token.py \
  /opt/sandbox-github/src/harness/

# What restarts the sandboxes. It runs in a pod of its own, and needs no packages.
COPY pi_roam/manager/src/sandbox_manager /opt/sandbox-manager/src/sandbox_manager

# Pi Roam doesn't start for a user without a name
RUN groupadd -g 10001 pi && useradd -u 10001 -g 10001 -m -s /bin/bash pi
ENV HOME=/home/pi
WORKDIR /home/pi
USER 10001:10001
EXPOSE 8799

# As process number 1, Pi Roam can't answer `pi-roam login`
ENTRYPOINT ["tini", "--"]
CMD ["pi-roam", "server", "--host", "0.0.0.0", "--port", "8799"]
