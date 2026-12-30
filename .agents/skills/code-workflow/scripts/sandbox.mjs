// Shows a pull request's app at a private address, behind the owner's login.
//
//   node sandbox.mjs start <branch> --dir <built frontend> [--api <backend port>]
//   node sandbox.mjs start <branch> --api <backend port>      (no frontend)
//   node sandbox.mjs list
//   node sandbox.mjs stop <branch>
//
// Only works in OpenHands on the home cluster, which sets SANDBOX_URLS. Each
// address leads through the login to a port here: see projects/openhands.
import { spawn } from "node:child_process";
import {
  createReadStream, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync,
} from "node:fs";
import http from "node:http";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { parseArgs } from "node:util";

const STATE = process.env.SANDBOX_STATE ?? path.join(tmpdir(), "hexrepo-sandboxes");
const FIRST_PORT = Number(process.env.SANDBOX_FIRST_PORT ?? 8101);
const URLS = (process.env.SANDBOX_URLS ?? "").split(",").filter(Boolean);
const NO_HOSTING = 3;
const START_ATTEMPTS = 50;
const TYPES = {
  ".css": "text/css", ".gif": "image/gif", ".gltf": "model/gltf+json", ".html": "text/html; charset=utf-8",
  ".ico": "image/x-icon", ".jpeg": "image/jpeg", ".jpg": "image/jpeg", ".js": "text/javascript",
  ".json": "application/json", ".mjs": "text/javascript", ".png": "image/png", ".svg": "image/svg+xml",
  ".wasm": "application/wasm", ".webmanifest": "application/manifest+json", ".webp": "image/webp",
  ".woff2": "font/woff2",
};

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const fail = (message, code = 1) => {
  console.error(message);
  process.exit(code);
};
const recordOf = (slot) => path.join(STATE, `${slot}.json`);

function isRunning(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

function running() {
  if (!existsSync(STATE)) return [];
  return readdirSync(STATE)
    .filter((name) => name.endsWith(".json"))
    .map((name) => JSON.parse(readFileSync(path.join(STATE, name), "utf8")))
    .filter(({ pid }) => isRunning(pid));
}

async function stop({ slot, pid }) {
  if (isRunning(pid)) process.kill(pid);
  while (isRunning(pid)) await sleep(20);
  rmSync(recordOf(slot), { force: true });
}

const canConnect = (port) =>
  new Promise((done) => {
    const socket = net.connect(port, "127.0.0.1");
    socket.once("connect", () => (socket.destroy(), done(true)));
    socket.once("error", () => done(false));
  });

// ---- What a visitor reaches

function sendFile(res, file) {
  res.writeHead(200, { "content-type": TYPES[path.extname(file)] ?? "application/octet-stream" });
  createReadStream(file).pipe(res);
}

function serveBuild(dir, pathname, res) {
  // Addresses are shared, so an offline worker would show an older sandbox.
  // A missing one makes the browser drop the copy it has.
  const isWorker = pathname === "/sw.js";
  if (pathname === "/registerSW.js") return res.writeHead(200, { "content-type": TYPES[".js"] }).end();
  const file = path.join(dir, pathname);
  const isInside = file === dir || file.startsWith(dir + path.sep);
  if (isInside && !isWorker && existsSync(file) && statSync(file).isFile()) return sendFile(res, file);
  if (isWorker || !isInside || path.extname(pathname)) return res.writeHead(404).end("Not found");
  return sendFile(res, path.join(dir, "index.html"));
}

function callBackend(port, req, res) {
  const cookie = (req.headers.cookie ?? "")
    .split("; ")
    .filter((item) => item && !item.startsWith("__Host-sandbox"))
    .join("; ");
  const { cookie: _, origin, referer, ...rest } = req.headers;
  const local = `localhost:${port}`;
  const headers = {
    ...rest,
    host: local,
    ...(origin && { origin: `http://${local}` }),
    ...(referer && { referer: `http://${local}/` }),
    ...(cookie && { cookie }),
  };
  const call = http.request({ host: "127.0.0.1", port, path: req.url, method: req.method, headers }, (answer) => {
    res.writeHead(answer.statusCode, answer.headers);
    answer.pipe(res);
  });
  call.on("error", () => (res.headersSent ? res.destroy() : res.writeHead(502).end("The sandbox's backend has stopped")));
  req.pipe(call);
}

function serve({ branch, port, dir, api }) {
  http
    .createServer((req, res) => {
      let pathname, wanted;
      try {
        const url = new URL(req.url, "http://sandbox");
        pathname = path.normalize(decodeURIComponent(url.pathname));
        wanted = url.searchParams.get("sandbox");
      } catch {
        return res.writeHead(400).end("Bad address");
      }
      res.setHeader("cache-control", "no-store");
      if (wanted && wanted !== branch) {
        return res.writeHead(410).end("This sandbox was replaced by a newer one. Ask the agent to start it again.");
      }
      if (api && (!dir || pathname.startsWith("/api/"))) return callBackend(api, req, res);
      return serveBuild(dir, pathname, res);
    })
    .listen(port, "0.0.0.0");
}

// ---- Commands

async function start(branch, { dir, api }) {
  if (!URLS.length) {
    fail("No sandbox hosting here: only OpenHands on the home cluster has it. Say so under **Not checked**.", NO_HOSTING);
  }
  if (!branch || (!dir && !api)) fail("Usage: sandbox.mjs start <branch> [--dir <folder>] [--api <port>]", 2);
  const folder = dir && path.resolve(dir);
  if (folder && !existsSync(path.join(folder, "index.html"))) fail(`No index.html in ${folder}. Build the app first.`);
  if (api && !(await canConnect(Number(api)))) fail(`Nothing answers on port ${api}. Start the backend first.`);

  const others = running();
  const slots = URLS.map((_, slot) => slot);
  const free = slots.find((slot) => !others.some((other) => other.slot === slot));
  const oldest = others.toSorted((a, b) => a.started - b.started)[0];
  const slot = others.find((other) => other.branch === branch)?.slot ?? free ?? oldest.slot;
  const previous = others.find((other) => other.slot === slot);
  if (previous) await stop(previous);
  if (previous && previous.branch !== branch) console.error(`Replaced the sandbox of ${previous.branch}`);

  const port = FIRST_PORT + slot;
  if (await canConnect(port)) fail(`Something else is using port ${port}`);
  const settings = { branch, port, dir: folder, api: api && Number(api) };
  const child = spawn(process.execPath, [import.meta.filename, "serve", JSON.stringify(settings)], {
    detached: true,
    stdio: "ignore",
  });
  child.unref();
  const record = { slot, branch, pid: child.pid, started: Date.now() };
  mkdirSync(STATE, { recursive: true });
  writeFileSync(recordOf(slot), JSON.stringify(record));

  let attempts = START_ATTEMPTS;
  while (!(await canConnect(port))) {
    if (!attempts--) {
      await stop(record);
      fail("The sandbox didn't start");
    }
    await sleep(100);
  }

  const base = URLS[slot].replace(/\/$/, "");
  const answer = await fetch(base, { redirect: "manual" }).catch(() => undefined);
  if (answer?.ok) {
    await stop(record);
    fail(`${base} answers without a login, so the sandbox was stopped. Tell the owner.`);
  }
  // The cluster's network rules normally stop the agent from reaching its own
  // address. "make k3s-verify" in projects/openhands checks the login from outside.
  if (answer && ![302, 401, 403].includes(answer.status)) {
    await stop(record);
    fail(`${base} doesn't lead to the login (${answer.status}). Say so under **Not checked**.`);
  }
  console.error(`Running on port ${port}. ${answer ? "The address asks for a login." : "The address can't be opened from in here, which is normal."}`);
  console.log(`${base}/?sandbox=${encodeURIComponent(branch)}`);
}

const { positionals, values } = parseArgs({
  allowPositionals: true,
  options: { dir: { type: "string" }, api: { type: "string" } },
});
const [command, name] = positionals;
if (command === "serve") serve(JSON.parse(name));
else if (command === "start") await start(name, values);
else if (command === "list") running().forEach(({ slot, branch }) => console.log(`${branch} ${URLS[slot]}`));
else if (command === "stop") await Promise.all(running().filter(({ branch }) => branch === name).map(stop));
else fail("Usage: sandbox.mjs start|list|stop", 2);
