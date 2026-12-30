# Pi Roam and the tools its agent needs. Public, so it holds no secrets.
# Build from projects/: docker build -f pi_roam/image/Dockerfile .
FROM node:26-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e
RUN apt-get update \
  && apt-get install -y --no-install-recommends \
    ca-certificates curl docker-buildx docker-cli docker-compose gh git jq make \
    openssh-client procps python3 ripgrep tini \
  && rm -rf /var/lib/apt/lists/*
RUN npm install -g @earendil-works/pi-roam@1.12.0 \
  && npm cache clean --force
COPY --from=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f /uv /uvx /usr/local/bin/

# Git and gh read the agent's one-hour GitHub token each time they run
COPY --chmod=755 openhands/infra/host/gh openhands/infra/host/git-credential-harness /usr/local/bin/
COPY --chmod=644 openhands/infra/host/gitconfig /etc/gitconfig
# Where Pi Roam finds the Claude key. The key itself is only on the cluster.
# The folder comes first, or it would get the file's mode and nobody could open it.
RUN mkdir -p /etc/pi
COPY --chmod=644 pi_roam/image/models.json /etc/pi/models.json

# Pi Roam doesn't start for a user without a name
RUN groupadd -g 10001 pi && useradd -u 10001 -g 10001 -m -s /bin/bash pi
ENV HOME=/home/pi
WORKDIR /home/pi
USER 10001:10001
EXPOSE 8799

# As process number 1, Pi Roam can't answer `pi-roam login`
ENTRYPOINT ["tini", "--"]
CMD ["pi-roam", "server", "--host", "0.0.0.0", "--port", "8799"]
