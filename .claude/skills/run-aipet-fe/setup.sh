#!/usr/bin/env bash
# Prepare headless Chromium for screenshotting aipet_fe without root.
# Installs Playwright + Chromium, unpacks the shared libraries and fonts
# Chromium needs from Ubuntu .debs into $QA_DIR, and writes a fontconfig file.
# Safe to re-run. Prints the env vars to export at the end.
set -euo pipefail

QA_DIR="${QA_DIR:-$HOME/.cache/aipet-qa}"
ROOT="$QA_DIR/root"
mkdir -p "$QA_DIR/debs" "$ROOT"

# Playwright lives outside the repo so package.json / pnpm-lock.yaml stay untouched
if [ ! -d "$QA_DIR/node_modules/playwright" ]; then
  (cd "$QA_DIR" && npm init -y >/dev/null && npm install --silent playwright@1)
fi
(cd "$QA_DIR" && npx playwright install chromium >/dev/null)

# Without fonts Chromium aborts (Skia FATAL) the first time it draws text
PACKAGES=(
  libnspr4 libnss3 libatk1.0-0t64 libatk-bridge2.0-0t64 libatspi2.0-0t64
  libx11-6 libxcb1 libxau6 libxdmcp6 libxcomposite1 libxdamage1 libxext6
  libxfixes3 libxrandr2 libxrender1 libxi6 libxkbcommon0 libgbm1 libdrm2
  libwayland-server0 libasound2t64 libbsd0 libmd0 libcups2t64
  libavahi-client3 libavahi-common3 libcairo2 libpixman-1-0 libxcb-render0
  libxcb-shm0 libpango-1.0-0 libfribidi0 libthai0 libdatrie1 libharfbuzz0b
  libgraphite2-3 libpng16-16t64 libfreetype6 libfontconfig1
  fonts-dejavu-core fonts-liberation
)
(cd "$QA_DIR/debs" && apt-get download "${PACKAGES[@]}" >/dev/null)
for deb in "$QA_DIR"/debs/*.deb; do dpkg -x "$deb" "$ROOT"; done

cat > "$QA_DIR/fonts.conf" <<EOF
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <dir>$ROOT/usr/share/fonts</dir>
  <cachedir>$QA_DIR/fontcache</cachedir>
  <alias><family>serif</family><prefer><family>DejaVu Serif</family></prefer></alias>
  <alias><family>sans-serif</family><prefer><family>DejaVu Sans</family></prefer></alias>
  <alias><family>monospace</family><prefer><family>DejaVu Sans Mono</family></prefer></alias>
</fontconfig>
EOF

CHROME_SHELL=$(ls -d "$HOME"/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell | tail -1)
MISSING=$(LD_LIBRARY_PATH="$ROOT/usr/lib/x86_64-linux-gnu" ldd "$CHROME_SHELL" | grep 'not found' || true)
if [ -n "$MISSING" ]; then
  echo "Still missing libraries:" >&2
  echo "$MISSING" >&2
  exit 1
fi

echo "export LD_LIBRARY_PATH=$ROOT/usr/lib/x86_64-linux-gnu"
echo "export FONTCONFIG_FILE=$QA_DIR/fonts.conf"
echo "export AIPET_QA_DIR=$QA_DIR"
