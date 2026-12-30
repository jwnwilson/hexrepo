#!/bin/bash
# Installs or updates frps on an Ubuntu 24.04 server. `make tunnel-server` runs it.
set -euo pipefail

# Keep the same version as app/kustomization.yaml
VERSION=0.73.0
SHA256=9fdf16309634dcee8ef9158de71384a923b7d0ddaa9a20bce86bcbab4d79a32e

cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

release=frp_${VERSION}_linux_amd64
curl -fsSL -o "$work/frp.tar.gz" \
  "https://github.com/fatedier/frp/releases/download/v$VERSION/$release.tar.gz"
echo "$SHA256  $work/frp.tar.gz" | sha256sum -c --quiet
tar -xzf "$work/frp.tar.gz" -C "$work" "$release/frps"
install -m 755 "$work/$release/frps" /usr/local/bin/frps

install -d -m 755 /etc/frp
./make-credentials.sh /etc/frp
install -m 644 frps.toml /etc/frp/frps.toml
install -m 644 frps.service /etc/systemd/system/frps.service

for port in 22 80 443 7000; do ufw allow "$port/tcp" > /dev/null; done
ufw --force enable > /dev/null

systemctl daemon-reload
systemctl enable --quiet frps
systemctl restart frps
sleep 2
systemctl is-active --quiet frps || { journalctl -u frps -n 20 --no-pager >&2; exit 1; }
echo "frps $VERSION is running."
