#!/bin/bash
# Creates the tunnel's token and the server's certificate in a folder, unless
# they exist. To replace one, delete it, then install and deploy again.
set -euo pipefail
umask 077
cd "$1"

[[ -s token ]] || openssl rand -hex 32 > token
if [[ ! -s server.key || ! -s server.crt ]]; then
  # The client trusts this exact certificate, so no outside authority is needed
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 \
    -subj /CN=frp-tunnel -addext subjectAltName=DNS:frp-tunnel \
    -keyout server.key -out server.crt 2> /dev/null
fi
