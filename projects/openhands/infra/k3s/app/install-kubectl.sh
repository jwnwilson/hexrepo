#!/bin/sh
# Puts kubectl in a folder, for the agent. Pi Roam uses this too. Keep the
# version within one minor release of the cluster's.
set -eu

VERSION=v1.36.8
CHECKSUM=ce77dd448bc306a1dee7b5913fa805b2dd1d6039340b8032b17be1b1c0c79f4d

wget -q -T 30 -O "$1/download" "https://dl.k8s.io/release/$VERSION/bin/linux/amd64/kubectl"
echo "$CHECKSUM  $1/download" | sha256sum -c -
chmod 755 "$1/download"
mv "$1/download" "$1/kubectl"
