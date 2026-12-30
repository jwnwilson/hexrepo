#!/bin/sh
# Runs in place of dockerd, inside its own network, and starts the real one.
# OpenHands' page holds its key, so the agent's containers must not load it.
# If the rule can't be added, Docker doesn't start.
#
# Someone who can start a privileged container on Docker's own network can remove
# the rule. That is the agent, which has the key anyway.
set -eu
iptables -w -t mangle -A POSTROUTING -d "${POD_IP:?}" -p tcp --dport 8000 -j DROP
exec /usr/local/bin/dockerd "$@"
