#!/bin/sh
# Puts kubectl in a folder, for the agent, and keeps a copy for the next pod, so that
# a restart needs no download: install-kubectl.sh <folder> <folder for the copy>
# Pi Roam uses this too. Keep the version within one minor release of the cluster's.
set -eu

VERSION=v1.36.8
CHECKSUM=ce77dd448bc306a1dee7b5913fa805b2dd1d6039340b8032b17be1b1c0c79f4d
new=$1/download
saved=$2/kubectl

# Always checks the file that will be used, never only the copy it came from
is_right() { echo "$CHECKSUM  $new" | sha256sum -c -; }

if ! { [ -f "$saved" ] && cp "$saved" "$new" && is_right; }; then
  wget -q -T 30 -O "$new" "https://dl.k8s.io/release/$VERSION/bin/linux/amd64/kubectl"
  is_right
  { cp "$new" "$saved.new" && mv "$saved.new" "$saved"; } ||
    echo "Couldn't keep a copy, so the next restart downloads it again." >&2
fi
chmod 755 "$new"
mv "$new" "$1/kubectl"
