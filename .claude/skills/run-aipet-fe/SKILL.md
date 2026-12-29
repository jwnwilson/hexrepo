---
name: run-aipet-fe
description: Run the aipet_fe frontend (Vite + React + Babylon.js) in a headless Linux container, screenshot the 3D scene or login page, and check the console. Use to QA aipet_fe UI changes.
---

# Run and screenshot aipet_fe

The app normally renders with WebGPU, which headless Chromium can't provide
without a GPU. `BabylonScene.tsx` falls back to WebGL automatically, and
`?engine=webgl` forces that path. Use it for QA so you get the same renderer
every time.

## 1. One-time browser setup (no root needed)

```bash
eval "$(bash .claude/skills/run-aipet-fe/setup.sh)"
```

This installs Playwright + Chromium into `~/.cache/aipet-qa`, unpacks the shared
libraries and fonts Chromium needs from Ubuntu `.deb`s, and exports
`LD_LIBRARY_PATH`, `FONTCONFIG_FILE` and `AIPET_QA_DIR`. Re-run the `eval` in each
new shell; it's quick once cached.

If you have root, `npx playwright install --with-deps chromium` plus
`apt-get install fonts-dejavu-core` replaces the library unpacking.

## 2. Start the dev server

```bash
cd projects/aipet_fe
corepack pnpm install --frozen-lockfile   # first time; ignore the esbuild "ignored build scripts" warning
corepack pnpm exec vite --port 8088 --strictPort --open=false > /tmp/aipet_fe_dev.log 2>&1 &
timeout 60 bash -c 'until curl -sf -o /dev/null http://localhost:8088; do sleep 1; done'
```

`.env` sets `VITE_DISABLE_AUTH=true`, so `/` goes straight to the 3D scene. To
QA the login and signup pages, start a second server with auth on (no file
changes needed):

```bash
VITE_DISABLE_AUTH=false corepack pnpm exec vite --port 8089 --strictPort --open=false > /tmp/aipet_fe_dev_auth.log 2>&1 &
```

Stop a server with `lsof -ti:8088 -sTCP:LISTEN | xargs -r kill`.

## 3. Screenshot and check

```bash
node .claude/skills/run-aipet-fe/screenshot.mjs 'http://localhost:8088/?engine=webgl' /tmp/aipet-scene.png
node .claude/skills/run-aipet-fe/screenshot.mjs http://localhost:8089/ /tmp/aipet-login.png 3000
```

Then read the PNG. A good scene shows the wooden room, the bunny, toys, the
"Bunny Status" panel and an FPS counter, and the script reports `engine: WebGL`.

## Expected noise

- `Failed to get recommendations for Bunny: Not Found` and other 404s: the
  backend (`aipet_be`) isn't running.
- Empty boxes before some Bunny Status lines: no emoji font in the container.
- About 4 fps: software rendering.

## Gotchas

- **No fonts means Chromium crashes.** Without `FONTCONFIG_FILE` pointing at real
  fonts, Chromium dies silently the first time it draws text, so every page
  "closes" after a moment. `setup.sh` handles this.
- **Don't force software WebGPU.** `--enable-unsafe-webgpu
  --use-webgpu-adapter=swiftshader` gets an adapter, but the device is lost as
  soon as Babylon draws to the canvas. Use the WebGL path.
