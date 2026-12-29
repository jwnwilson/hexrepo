// Load an aipet_fe URL in headless Chromium, wait for the page to settle,
// save a screenshot and report the Babylon engine, FPS and page errors.
// Usage: node screenshot.mjs <url> <out.png> [waitMs]
import { createRequire } from "node:module";
import { join } from "node:path";

const require = createRequire(join(process.env.AIPET_QA_DIR, "package.json"));
const { chromium } = require("playwright");

const [url, out, waitMs = "8000"] = process.argv.slice(2);
if (!url || !out) {
  console.error("Usage: node screenshot.mjs <url> <out.png> [waitMs]");
  process.exit(2);
}

const browser = await chromium.launch({ args: ["--no-sandbox", "--enable-unsafe-swiftshader"] });
const page = await (await browser.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
const pageErrors = [];
page.on("pageerror", (e) => pageErrors.push(e.message));
page.on("console", (m) => {
  if (m.type() === "error") console.log(`[console.error] ${m.text()}`);
});

await page.goto(url, { waitUntil: "load" });
await page.waitForTimeout(Number(waitMs));
await page.screenshot({ path: out });

const engine = await page.getAttribute("canvas[data-engine]", "data-engine", { timeout: 1000 }).catch(() => null);
const fps = await page.locator("#display-fps").innerText({ timeout: 1000 }).catch(() => null);
console.log(`screenshot: ${out}`);
console.log(`engine: ${engine ?? "n/a (no scene on this page)"}`);
console.log(`fps: ${fps ?? "n/a"}`);
console.log(`page errors: ${pageErrors.length ? pageErrors.join(" | ") : "none"}`);
await browser.close();
