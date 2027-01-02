// Opens a page in headless Chromium, runs your steps, and saves a GIF and screenshots.
//
//   node record.mjs <url> <output folder> [steps.mjs] [--no-gif]
//
// steps.mjs: export default async (page, shot) => { await page.click("text=Save"); await shot("saved") }
// Saves demo.gif, final.png and one PNG for each shot(). Exits 1 if a step fails or the page throws.
// Needs playwright and ffmpeg-static in $PR_MEDIA_TOOLS (default ~/.cache/pr-media).
import { execFileSync, spawnSync } from "node:child_process";
import { mkdirSync, rmSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { homedir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const SIZE = { width: 1280, height: 800 };
const SETTLE_MS = 1500;
const STEP_TIMEOUT_MS = 15000;
const MAX_GIF_MB = 10; // GitHub shows bigger images slowly or not at all

const args = process.argv.slice(2);
const makeGif = !args.includes("--no-gif");
const [url, folder, stepsFile] = args.filter((arg) => !arg.startsWith("--"));
if (!url || !folder) {
  console.error("Usage: node record.mjs <url> <output folder> [steps.mjs] [--no-gif]");
  process.exit(2);
}

const tools = process.env.PR_MEDIA_TOOLS ?? join(homedir(), ".cache/pr-media");
const require = createRequire(join(tools, "package.json"));
const { chromium } = require("playwright");
const ffmpeg = makeGif ? require("ffmpeg-static") : null;
if (makeGif && spawnSync(ffmpeg, ["-version"]).status !== 0) {
  console.error(`ffmpeg is missing or broken. Run: (cd "${tools}" && rm -f "${ffmpeg}" && node node_modules/ffmpeg-static/install.js)`);
  process.exit(2);
}
const out = resolve(folder);
mkdirSync(out, { recursive: true });

const steps = stepsFile ? (await import(pathToFileURL(resolve(stepsFile)).href)).default : async () => {};
const problems = [];
// Software rendering, so 3D pages work without a graphics card
const browser = await chromium.launch({ args: ["--enable-unsafe-swiftshader"] });
const context = await browser.newContext({
  viewport: SIZE,
  ...(makeGif && { recordVideo: { dir: out, size: SIZE } }),
});
const page = await context.newPage();
page.setDefaultTimeout(STEP_TIMEOUT_MS);
page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));
page.on("console", (message) => message.type() === "error" && console.log(`console error: ${message.text()}`));
const shot = (name) => page.screenshot({ path: join(out, `${name}.png`) });

try {
  await page.goto(url, { waitUntil: "load" });
  await page.waitForTimeout(SETTLE_MS);
  await steps(page, shot);
  await page.waitForTimeout(SETTLE_MS);
} catch (error) {
  problems.push(`step failed: ${error.message}`);
}
await shot("final");
const video = makeGif ? await page.video().path() : null;
await context.close(); // finishes writing the video
await browser.close();

if (video) {
  const gif = join(out, "demo.gif");
  const filter = "fps=8,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer";
  execFileSync(ffmpeg, ["-y", "-loglevel", "error", "-i", video, "-vf", filter, gif]);
  rmSync(video);
  const megabytes = statSync(gif).size / 1e6;
  console.log(`${gif} (${megabytes.toFixed(1)} MB)`);
  if (megabytes > MAX_GIF_MB) problems.push(`demo.gif is over ${MAX_GIF_MB} MB: shorten the steps`);
}
console.log(join(out, "final.png"));
problems.forEach((problem) => console.error(problem));
process.exit(problems.length ? 1 : 0);
