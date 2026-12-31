// Shows a pull request's app at a private address, behind the owner's login.
//
//   node sandbox.mjs start <branch> --dir <built frontend> [--api <backend port>]
//   node sandbox.mjs start <branch> --api <backend port>      (no frontend)
//   node sandbox.mjs start <branch> --live "<command>" --port <dev server's port>
//                    [--api <backend port>] [--route <prefix>=<port>]...
//   node sandbox.mjs list
//   node sandbox.mjs stop <branch>
//   node sandbox.mjs restore       (OpenHands runs this when it starts)
//
// Only works in OpenHands on the home cluster, which sets SANDBOX_URLS. Each
// address leads through the login to a port here: see projects/openhands.
//
// With --live the address shows a dev server, which the command starts in the
// current folder. /api/ goes to --api, and a --route's prefix is taken off.
import { spawn } from "node:child_process";
import {
  appendFileSync, closeSync, copyFileSync, createReadStream, existsSync, mkdirSync, openSync, readFileSync, readdirSync,
  rmSync, statSync, writeFileSync,
} from "node:fs";
import http from "node:http";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { pipeline } from "node:stream";
import { parseArgs } from "node:util";

const STATE = process.env.SANDBOX_STATE ?? path.join(tmpdir(), "hexrepo-sandboxes");
const FIRST_PORT = Number(process.env.SANDBOX_FIRST_PORT ?? 8101);
const URLS = (process.env.SANDBOX_URLS ?? "").split(",").filter(Boolean).map((url) => url.replace(/\/$/, ""));
const NO_HOSTING = 3;
const START_ATTEMPTS = 50;
const LIVE_START_SECONDS = 120;
const STOP_SECONDS = 5;
const LOG_LINES = 20;
const IDENTITY = "/__sandbox";
const TYPES = {
  ".css": "text/css", ".gif": "image/gif", ".gltf": "model/gltf+json", ".html": "text/html; charset=utf-8",
  ".ico": "image/x-icon", ".jpeg": "image/jpeg", ".jpg": "image/jpeg", ".js": "text/javascript",
  ".json": "application/json", ".mjs": "text/javascript", ".png": "image/png", ".svg": "image/svg+xml",
  ".wasm": "application/wasm", ".webmanifest": "application/manifest+json", ".webp": "image/webp",
  ".woff2": "font/woff2",
};

// Where to connect. A build's backend is at IPv4. In live mode it is either
// address of "localhost", as a dev server may listen on IPv6 only. They are
// given here because Linux leaves ::1 out of a lookup if only loopback has IPv6.
const IPV4 = { host: "127.0.0.1" };
const BOTH_ADDRESSES = [{ address: "127.0.0.1", family: 4 }, { address: "::1", family: 6 }];
const LOCALHOST = {
  host: "localhost",
  autoSelectFamily: true, // tries each in turn, and asks the lookup for a list
  lookup: (_host, _options, done) => process.nextTick(done, null, BOTH_ADDRESSES),
};

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const fail = (message, code = 1) => {
  console.error(message);
  process.exit(code);
};
const recordOf = (slot) => path.join(STATE, `${slot}.json`);
const logOf = (slot) => path.join(STATE, `${slot}.log`);

function isRunning(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

function saved() {
  if (!existsSync(STATE)) return [];
  return readdirSync(STATE)
    .filter((name) => name.endsWith(".json"))
    .map((name) => JSON.parse(readFileSync(path.join(STATE, name), "utf8")));
}

// Asks the sandbox itself, because after a restart a saved process number can
// belong to something else
async function identify({ port, branch }) {
  try {
    const answer = await fetch(`http://127.0.0.1:${port}${IDENTITY}`);
    const found = await answer.json();
    return found.branch === branch ? found : undefined;
  } catch {
    return undefined;
  }
}

const findProcess = async (record) => (await identify(record))?.pid;

async function running() {
  const records = await Promise.all(saved().map(async (record) => ({ ...record, pid: await findProcess(record) })));
  return records.filter(({ pid }) => pid);
}

async function stop({ slot, pid }) {
  if (isRunning(pid)) process.kill(pid);
  while (isRunning(pid)) await sleep(20);
  rmSync(recordOf(slot), { force: true });
}

const canConnect = (port, to = IPV4) =>
  new Promise((done) => {
    const socket = net.connect({ port, ...to });
    socket.once("connect", () => (socket.destroy(), done(true)));
    socket.once("error", () => done(false));
  });

// ---- What a visitor reaches

function sendFile(res, file) {
  res.writeHead(200, { "content-type": TYPES[path.extname(file)] ?? "application/octet-stream" });
  createReadStream(file).pipe(res);
}

// Addresses are shared, so an offline worker would show an older sandbox.
// A missing one makes the browser drop the copy it has. True if it answered.
function blockWorker(pathname, res) {
  if (pathname === "/registerSW.js") res.writeHead(200, { "content-type": TYPES[".js"] }).end();
  else if (pathname === "/sw.js") res.writeHead(404).end("Not found");
  else return false;
  return true;
}

function serveBuild(dir, pathname, res) {
  if (blockWorker(pathname, res)) return res;
  const file = path.join(dir, pathname);
  const isInside = file === dir || file.startsWith(dir + path.sep);
  if (isInside && existsSync(file) && statSync(file).isFile()) return sendFile(res, file);
  const page = path.join(dir, "index.html");
  if (!isInside || path.extname(pathname) || !existsSync(page)) return res.writeHead(404).end("Not found");
  return sendFile(res, page);
}

// The headers of a local visitor, without the login's cookie
function localHeaders(port, req) {
  const cookie = (req.headers.cookie ?? "")
    .split("; ")
    .filter((item) => item && !item.startsWith("__Host-sandbox"))
    .join("; ");
  const { cookie: _, origin, referer, ...rest } = req.headers;
  const local = `localhost:${port}`;
  return {
    ...rest,
    host: local,
    ...(origin && { origin: `http://${local}` }),
    ...(referer && { referer: `http://${local}/` }),
    ...(cookie && { cookie }),
  };
}

// Where a live sandbox sends an address: a route, then /api/, then the dev server
function targetOf(url, { api, live }) {
  const [pathname] = url.split("?", 1);
  const route = live.routes
    .filter(({ prefix }) => pathname === prefix || pathname.startsWith(`${prefix}/`))
    .toSorted((a, b) => b.prefix.length - a.prefix.length)[0];
  if (route) {
    const rest = url.slice(route.prefix.length);
    return { port: route.port, path: rest.startsWith("/") ? rest : `/${rest}` };
  }
  return { port: api && pathname.startsWith("/api/") ? api : live.port, path: url };
}

const callOptions = ({ port, path }, req, to) => ({
  ...to, port, path, method: req.method, headers: localHeaders(port, req),
});

const stoppedMessage = (port) =>
  `Nothing is running on port ${port} behind this sandbox. Ask the agent to start it again.`;

// "replaced" are headers to send instead of the answer's own
function forward(options, req, res, message, replaced) {
  const call = http.request(options, (answer) => {
    res.writeHead(answer.statusCode, { ...answer.headers, ...replaced });
    // If either side goes halfway, so does the other. There is nobody left to tell
    pipeline(answer, res, () => {});
  });
  // The visitor left, perhaps before there was an answer
  res.on("close", () => res.writableFinished || call.destroy());
  call.on("error", () => (res.headersSent ? res.destroy() : res.writeHead(502).end(message)));
  req.pipe(call);
}

const headOf = ({ statusCode, statusMessage, rawHeaders }) => {
  const lines = rawHeaders.flatMap((name, i) => (i % 2 ? [] : [`${name}: ${rawHeaders[i + 1]}`]));
  return [`HTTP/1.1 ${statusCode} ${statusMessage}`, ...lines, "", ""].join("\r\n");
};

// Joins the two sides of a WebSocket, and ends both when either one goes
function join(socket, other) {
  other.on("error", () => socket.destroy());
  other.on("close", () => socket.destroy());
  socket.on("close", () => other.destroy());
  socket.pipe(other).pipe(socket);
}

function forwardUpgrade(record, req, socket, head) {
  socket.on("error", () => socket.destroy());
  const target = targetOf(req.url, record);
  const call = http.request({ ...callOptions(target, req, LOCALHOST), agent: false });
  socket.on("close", () => call.destroy());
  call.on("upgrade", (answer, other, otherHead) => {
    socket.write(headOf(answer));
    socket.write(otherHead);
    other.write(head);
    join(socket, other);
  });
  // It answered without upgrading
  call.on("response", (answer) => {
    socket.end(`HTTP/1.1 ${answer.statusCode} ${answer.statusMessage}\r\nConnection: close\r\n\r\n`);
    answer.resume();
  });
  call.on("error", () => socket.end("HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n"));
  call.end();
}

function handle(record, devServer, req, res) {
  const { branch, dir, api, live } = record;
  let pathname, wanted;
  try {
    const url = new URL(req.url, "http://sandbox");
    pathname = path.normalize(decodeURIComponent(url.pathname));
    wanted = url.searchParams.get("sandbox");
  } catch {
    return res.writeHead(400).end("Bad address");
  }
  res.setHeader("cache-control", "no-store");
  if (pathname === IDENTITY) {
    return res.end(JSON.stringify({ branch, pid: process.pid, failed: devServer?.hasFailed() }));
  }
  if (wanted && wanted !== branch) {
    return res.writeHead(410).end("This sandbox was replaced by a newer one. Ask the agent to start it again.");
  }
  if (live) {
    if (blockWorker(pathname, res)) return res;
    const target = targetOf(req.url, record);
    // A dev server lets some files be kept for a year, at an address that moves on
    const headers = { "cache-control": "no-store" };
    return forward(callOptions(target, req, LOCALHOST), req, res, stoppedMessage(target.port), headers);
  }
  if (api && (!dir || pathname.startsWith("/api/"))) {
    const options = callOptions({ port: api, path: req.url }, req, IPV4);
    return forward(options, req, res, "The sandbox's backend has stopped");
  }
  return serveBuild(dir, pathname, res);
}

// ---- The dev server

// False once nothing of the group is left. Some systems answer EPERM, not
// ESRCH, when all that is left are processes that have already ended.
function signalGroup(pid, signal) {
  try {
    process.kill(-pid, signal);
    return true;
  } catch (error) {
    if (error.code === "ESRCH" || error.code === "EPERM") return false;
    throw error;
  }
}

async function endGroup(pid) {
  let waits = STOP_SECONDS * 10;
  let isLeft = signalGroup(pid, "SIGTERM");
  while (isLeft && waits--) {
    await sleep(100);
    isLeft = signalGroup(pid, 0);
  }
  if (isLeft) signalGroup(pid, "SIGKILL");
}

// A group of its own, so that stopping also ends whatever the command started
function startDevServer(slot, { command, cwd }) {
  mkdirSync(STATE, { recursive: true });
  const log = openSync(logOf(slot), "w");
  const env = { ...process.env, BROWSER: "none" };
  const child = spawn(command, { shell: true, detached: true, cwd, env, stdio: ["ignore", log, log] });
  closeSync(log);
  let hasFailed = false;
  child.on("error", (error) => {
    hasFailed = true;
    appendFileSync(logOf(slot), `${error.message}\n`);
  });
  child.on("exit", (code) => (hasFailed = code !== 0));
  return { hasFailed: () => hasFailed, stop: async () => child.pid && endGroup(child.pid) };
}

function serve(record) {
  const { slot, port, live } = record;
  let devServer;
  const server = http.createServer((req, res) => handle(record, devServer, req, res));
  if (live) server.on("upgrade", (req, socket, head) => forwardUpgrade(record, req, socket, head));
  // Only once the port is ours, or a failure here would leave the dev server behind
  server.listen(port, "0.0.0.0", () => {
    if (!live) return;
    devServer = startDevServer(slot, live);
    const end = () => devServer.stop().finally(() => process.exit());
    process.on("SIGTERM", end);
    process.on("SIGINT", end);
  });
}

// ---- Commands

const logEnd = (slot) =>
  existsSync(logOf(slot)) ? readFileSync(logOf(slot), "utf8").trimEnd().split("\n").slice(-LOG_LINES).join("\n") : "";

async function devServerStarted({ port, branch, live }) {
  for (let attempts = LIVE_START_SECONDS * 10; attempts > 0; attempts--) {
    if (await canConnect(live.port, LOCALHOST)) return true;
    const sandbox = await identify({ port, branch });
    if (!sandbox || sandbox.failed) return false;
    await sleep(100);
  }
  return false;
}

// Resolves to what the public address answered. Leaves nothing running if it fails.
async function launch({ slot, branch, port, dir, api, live }) {
  // Or a server that was already there would be taken for the dev server
  if (live && (await canConnect(live.port, LOCALHOST))) throw new Error(`Something else is using port ${live.port}`);
  const settings = JSON.stringify({ slot, branch, port, dir, api, live });
  const child = spawn(process.execPath, [import.meta.filename, "serve", settings], { detached: true, stdio: "ignore" });
  child.on("error", () => {});
  child.unref();
  const { pid } = child;
  const giveUp = async (reason) => {
    if (pid) await stop({ slot, pid });
    throw new Error(reason);
  };

  let attempts = START_ATTEMPTS;
  while (!(await findProcess({ port, branch }))) {
    if (!attempts--) await giveUp("The sandbox didn't start");
    await sleep(100);
  }
  if (live && !(await devServerStarted({ port, branch, live }))) {
    await giveUp(`The dev server didn't start. The end of ${logOf(slot)}:\n${logEnd(slot)}`);
  }

  const base = URLS[slot];
  const answer = await fetch(base, { redirect: "manual" }).catch(() => undefined);
  if (answer?.ok) await giveUp(`${base} answers without a login, so the sandbox was stopped. Tell the owner.`);
  // The cluster's network rules normally stop the agent from reaching its own
  // address. "make k3s-verify" in projects/openhands checks the login from outside.
  if (answer && ![302, 401, 403].includes(answer.status)) {
    await giveUp(`${base} doesn't lead to the login (${answer.status}). Say so under **Not checked**.`);
  }
  return answer;
}

// Brings back what ran before OpenHands restarted. Backends don't come back.
async function restore() {
  const wanted = saved().filter(({ slot }) => slot < URLS.length);
  const alive = await running();
  const stopped = wanted.filter(({ slot }) => !alive.some((other) => other.slot === slot));
  await Promise.all(
    stopped.map(async (record) => {
      if (record.dir && !existsSync(path.join(record.dir, "index.html"))) {
        rmSync(recordOf(record.slot));
        return console.error(`The build of ${record.branch} is gone`);
      }
      if (record.live && !existsSync(record.live.cwd)) {
        rmSync(recordOf(record.slot));
        return console.error(`The folder of ${record.branch} is gone`);
      }
      if (await canConnect(record.port)) return console.error(`Something else is using port ${record.port}`);
      return launch(record).then(
        () => console.error(`Restored ${record.branch}`),
        (error) => console.error(`${record.branch}: ${error.message}`),
      );
    }),
  );
}

const isPort = (text) => /^\d+$/.test(text ?? "") && Number(text) > 0 && Number(text) < 65536;

// The record's "live" part, from --live, --port and --route
function liveOf({ live: command, port, route = [], dir }) {
  if (command === undefined) {
    if (port || route.length) fail("--port and --route only go with --live", 2);
    return undefined;
  }
  if (!command || !isPort(port) || dir) fail("--live needs a command and --port <port>, and no --dir", 2);
  const routes = route.map((item) => {
    const [, prefix, to] = item.match(/^(\/[^=?]*[^=?/])\/?=(\d+)$/) ?? [];
    if (!prefix || !isPort(to)) fail(`Not a route: ${item}. Write it like /game=2567`, 2);
    return { prefix, port: Number(to) };
  });
  return { command, cwd: process.cwd(), port: Number(port), routes };
}

async function start(branch, values) {
  const { dir, api } = values;
  if (!URLS.length) {
    fail("No sandbox hosting here: only OpenHands on the home cluster has it. Say so under **Not checked**.", NO_HOSTING);
  }
  const live = liveOf(values);
  if (!branch || (!dir && !api && !live)) {
    fail("Usage: sandbox.mjs start <branch> [--dir <folder> | --live <command> --port <port>] [--api <port>]", 2);
  }
  const folder = dir && path.resolve(dir);
  if (folder && !existsSync(path.join(folder, "index.html"))) fail(`No index.html in ${folder}. Build the app first.`);
  if (api && !(await canConnect(Number(api), live && LOCALHOST))) {
    fail(`Nothing answers on port ${api}. Start the backend first.`);
  }

  const others = await running();
  const slots = URLS.map((_, slot) => slot);
  const free = slots.find((slot) => !others.some((other) => other.slot === slot));
  const oldest = others.toSorted((a, b) => a.started - b.started)[0];
  const slot = others.find((other) => other.branch === branch)?.slot ?? free ?? oldest.slot;
  const previous = others.find((other) => other.slot === slot);
  if (previous) await stop(previous);
  if (previous && previous.branch !== branch) console.error(`Replaced the sandbox of ${previous.branch}`);

  const port = FIRST_PORT + slot;
  if (await canConnect(port)) fail(`Something else is using port ${port}`);
  const record = { slot, branch, port, dir: folder, api: api && Number(api), live, started: Date.now() };
  // Saved first, so that "stop" can find it if this command is interrupted
  mkdirSync(STATE, { recursive: true });
  writeFileSync(recordOf(slot), JSON.stringify(record));
  const answer = await launch(record).catch((error) => {
    rmSync(recordOf(slot), { force: true });
    fail(error.message);
  });
  // The clone this script is in may be gone by the next restart
  const copy = path.join(STATE, "sandbox.mjs");
  if (copy !== import.meta.filename) copyFileSync(import.meta.filename, copy);

  console.error(`Running on port ${port}. ${answer ? "The address asks for a login." : "The address can't be opened from in here, which is normal."}`);
  console.log(`${URLS[slot]}/?sandbox=${encodeURIComponent(branch)}`);
}

const { positionals, values } = parseArgs({
  allowPositionals: true,
  options: {
    dir: { type: "string" },
    api: { type: "string" },
    live: { type: "string" },
    port: { type: "string" },
    route: { type: "string", multiple: true },
  },
});
const [command, name] = positionals;
if (command === "serve") serve(JSON.parse(name));
else if (command === "start") await start(name, values);
else if (command === "list") (await running()).forEach(({ slot, branch }) => console.log(`${branch} ${URLS[slot]}`));
else if (command === "stop") await Promise.all((await running()).filter(({ branch }) => branch === name).map(stop));
else if (command === "restore") await restore();
else fail("Usage: sandbox.mjs start|list|stop|restore", 2);
