// node --test .agents/skills/code-workflow/scripts/sandbox.live.test.mjs
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, beforeEach, afterEach, test } from "node:test";

const SCRIPT = path.join(import.meta.dirname, "sandbox.mjs");
const FIRST_PORT = 18201; // sandbox.test.mjs runs at the same time, from 18101

const WAIT_SECONDS = 10;

// Both addresses of "localhost": a lookup by name can leave one out
const LOCALHOST = {
  host: "localhost",
  autoSelectFamily: true,
  lookup: (_host, _options, done) => done(null, [{ address: "127.0.0.1", family: 4 }, { address: "::1", family: 6 }]),
};

// Makes name lookups behave as on a Linux machine whose only IPv6 is loopback:
// connecting to "localhost" then tries 127.0.0.1 alone
const NO_IPV6_BY_NAME = `
const dns = require("node:dns");
const lookup = dns.lookup;
dns.lookup = (host, options, done) => {
  if (host !== "localhost" || !(options.hints & dns.ADDRCONFIG)) return lookup(host, options, done);
  const found = { address: "127.0.0.1", family: 4 };
  process.nextTick(() => (options.all ? done(null, [found]) : done(null, found.address, found.family)));
};
`;

// Listens on "localhost", as Vite does, which may be IPv6 only
const DEV_SERVER = `
import http from "node:http";
import { writeFileSync } from "node:fs";
const seen = (req) => ["url: " + req.url, "host: " + req.headers.host, "origin: " + req.headers.origin,
  "cookie: " + req.headers.cookie, "browser: " + process.env.BROWSER].join("\\n");
const server = http.createServer((req, res) => {
  if (req.url === "/half") return res.write("half", () => process.exit(1));
  if (req.url === "/silent" || req.url === "/endless") {
    writeFileSync("asked", "");
    res.on("close", () => writeFileSync("left", ""));
    if (req.url === "/endless") res.write("start");
    return;
  }
  res.setHeader("cache-control", "public, max-age=31536000, immutable"); // as Vite does for its dependencies
  res.end(seen(req));
});
server.on("upgrade", (req, socket) => {
  socket.write("HTTP/1.1 101 Switching Protocols\\r\\nConnection: Upgrade\\r\\nUpgrade: websocket\\r\\n" +
    "x-url: " + req.url + "\\r\\nx-origin: " + req.headers.origin + "\\r\\nx-cookie: " + req.headers.cookie + "\\r\\n\\r\\n");
  socket.pipe(socket);
});
server.listen(Number(process.argv[2]), process.argv[3] ?? "localhost");
`;

// Starts a child that ignores being asked to stop, and notes both processes
const PARENT = `
import { spawn } from "node:child_process";
import { writeFileSync } from "node:fs";
const child = spawn(process.execPath, ["-e", "process.on('SIGTERM', () => {}); console.log(1); setInterval(() => {}, 1000)"]);
child.stdout.once("data", () => {
  writeFileSync("pids.json", JSON.stringify([process.pid, child.pid]));
  import("./dev.mjs");
});
`;

// Pauses a "start" where it waits, for as long as the file "hold" exists
const HOLD_START = `
const { existsSync } = require("node:fs");
const later = globalThis.setTimeout;
if (process.argv[2] === "start") {
  globalThis.setTimeout = (done, ms) => later(function check() {
    if (existsSync("hold")) later(check, 20);
    else done();
  }, ms);
}
`;

let login, folder, app, env;

before(async () => {
  login = http.createServer((_, res) => res.writeHead(302, { location: "https://login.example" }).end());
  await new Promise((done) => login.listen(0, "127.0.0.1", done));
});
after(() => login.close());

beforeEach(() => {
  folder = mkdtempSync(path.join(tmpdir(), "sandbox-live-test-"));
  app = path.join(folder, "app");
  mkdirSync(app);
  writeFileSync(path.join(app, "dev.mjs"), DEV_SERVER);
  writeFileSync(path.join(app, "parent.mjs"), PARENT);
  const base = `http://127.0.0.1:${login.address().port}`;
  env = {
    ...process.env,
    SANDBOX_URLS: `${base}/one,${base}/two`,
    SANDBOX_FIRST_PORT: String(FIRST_PORT),
    SANDBOX_STATE: path.join(folder, "state"),
  };
});
afterEach(async () => {
  await run("stop", "a");
  rmSync(folder, { recursive: true, force: true });
});

const run = (...args) =>
  new Promise((done) =>
    execFile("node", [SCRIPT, ...args], { env, cwd: existsSync(app) ? app : folder }, (error, stdout, stderr) =>
      done({ code: error?.code ?? 0, stdout: stdout.trim(), stderr }),
    ),
  );

const answers = (port) =>
  new Promise((done) => {
    const socket = net.connect({ port, ...LOCALHOST });
    socket.once("connect", () => (socket.destroy(), done(true)));
    socket.once("error", () => done(false));
  });

// At both addresses, as another program can have the same port at the other one
async function freePort() {
  const port = await new Promise((done) => {
    const server = net.createServer();
    server.listen(0, "localhost", () => {
      const { port } = server.address();
      server.close(() => done(port));
    });
  });
  return (await answers(port)) ? freePort() : port;
}

async function waitFor(what, isDone) {
  const end = Date.now() + WAIT_SECONDS * 1000;
  while (!(await isDone())) {
    if (Date.now() > end) throw new Error(`Waited ${WAIT_SECONDS} seconds for ${what}`);
    await new Promise((done) => setTimeout(done, 20));
  }
}

const devServer = (port, file = "dev.mjs") => `"${process.execPath}" ${file} ${port}`;

// Starts sandbox "a" with a dev server, and returns that server's port
async function startLive(...more) {
  const port = await freePort();
  const { code, stderr } = await run("start", "a", "--live", devServer(port), "--port", String(port), ...more);
  assert.equal(code, 0, stderr);
  return port;
}

// A backend of its own, outside the sandbox
async function backend(t, ...host) {
  const port = await freePort();
  const child = execFile(process.execPath, [path.join(app, "dev.mjs"), String(port), ...host]);
  t.after(() => child.kill());
  await waitFor(`the backend on port ${port}`, () => answers(port));
  return port;
}

const get = (url, options) => fetch(`http://127.0.0.1:${FIRST_PORT}${url}`, options);

// Upgrades to a WebSocket, sends some bytes and returns everything that came back
const upgrade = (url) =>
  new Promise((done, failed) => {
    const socket = net.connect(FIRST_PORT, "127.0.0.1");
    let received = "";
    socket.setTimeout(3000, () => socket.destroy(new Error(`No echo, only: ${received}`)));
    socket.on("error", failed);
    socket.on("data", (data) => {
      const hadHeaders = received.includes("\r\n\r\n");
      received += data;
      if (!hadHeaders && received.includes("\r\n\r\n")) socket.write("ping");
      if (received.endsWith("ping")) (socket.destroy(), done(received));
    });
    socket.write(
      `GET ${url} HTTP/1.1\r\nHost: sandbox.example\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n` +
        "Origin: https://sandbox.example\r\nCookie: __Host-sandbox=x; mine=z\r\n\r\n",
    );
  });

test("passes pages to the dev server as local ones", async () => {
  const port = await startLive();
  const headers = { cookie: "__Host-sandbox=x; __Host-sandbox_1=y; mine=z" };
  const body = await (await get("/src/main.js?x=1", { headers })).text();
  assert.match(body, /^url: \/src\/main\.js\?x=1$/m);
  assert.match(body, new RegExp(`^host: localhost:${port}$`, "m"));
  assert.match(body, /^cookie: mine=z$/m);
  assert.match(body, /^browser: none$/m);
});

test("never shows another sandbox at the same address, in live mode too", async () => {
  await startLive();
  assert.equal((await get("/?sandbox=other")).status, 410);
  // Nor lets the browser keep this one after the address moves on
  assert.equal((await get("/sw.js")).status, 404);
  assert.equal(await (await get("/registerSW.js")).text(), "");
  assert.equal((await get("/node_modules/.vite/deps/react.js?v=1")).headers.get("cache-control"), "no-store");
});

test("reaches servers that listen on IPv6 only, where a lookup of localhost leaves it out", async (t) => {
  writeFileSync(path.join(folder, "lookup.cjs"), NO_IPV6_BY_NAME);
  env.NODE_OPTIONS = `--require "${path.join(folder, "lookup.cjs")}"`;
  const api = await backend(t, "::1");
  const port = await freePort();
  const command = `${devServer(port)} ::1`;
  const { code, stderr } = await run("start", "a", "--live", command, "--port", String(port), "--api", String(api));
  assert.equal(code, 0, stderr);
  assert.match(await (await get("/")).text(), new RegExp(`host: localhost:${port}`));
  assert.match(await (await get("/api/x")).text(), new RegExp(`host: localhost:${api}`));
  assert.match(await upgrade("/hmr"), /^HTTP\/1\.1 101 /);
  // And never takes a server that was already there for the dev server
  const second = await run("start", "b", "--live", "exit 1", "--port", String(api));
  assert.equal(second.code, 1);
  assert.match(second.stderr, new RegExp(`using port ${api}`));
});

test("passes WebSockets on, both ways", async () => {
  const port = await startLive();
  const received = await upgrade("/hmr?token=1");
  assert.match(received, /^HTTP\/1\.1 101 /);
  assert.ok(received.includes("x-url: /hmr?token=1\r\n"), received);
  assert.ok(received.includes(`x-origin: http://localhost:${port}\r\n`), received);
  assert.ok(received.includes("x-cookie: mine=z\r\n"), received);
});

test("sends /api/ to the backend, for pages and WebSockets", async (t) => {
  const api = await backend(t);
  await startLive("--api", String(api));
  const body = await (await get("/api/x")).text();
  assert.match(body, /^url: \/api\/x$/m);
  assert.match(body, new RegExp(`^host: localhost:${api}$`, "m"));
  assert.ok((await upgrade("/api/ws")).includes(`x-origin: http://localhost:${api}\r\n`));
});

test("sends a route to its port without the prefix", async (t) => {
  const game = await backend(t);
  const port = await startLive("--route", `/game=${game}`);
  const seen = async (url) => (await (await get(url)).text()).split("\n").slice(0, 2).join(" ");
  assert.equal(await seen("/game/matchmake/x?y=1"), `url: /matchmake/x?y=1 host: localhost:${game}`);
  assert.equal(await seen("/game"), `url: / host: localhost:${game}`);
  assert.equal(await seen("/games"), `url: /games host: localhost:${port}`);
  assert.ok((await upgrade("/game/room")).includes("x-url: /room\r\n"));
});

test("ends a page whose dev server died halfway through it, and says so on the next", async () => {
  await startLive();
  const half = await get("/half", { signal: AbortSignal.timeout(5000) });
  await assert.rejects(half.text(), TypeError); // and not a TimeoutError
  const next = await get("/");
  assert.equal(next.status, 502);
  assert.match(await next.text(), /Nothing is running/);
});

for (const url of ["/silent", "/endless"]) {
  test(`stops asking the dev server for ${url} when the visitor leaves`, async () => {
    await startLive();
    const visitor = http.get({ port: FIRST_PORT, host: "127.0.0.1", path: url });
    visitor.on("error", () => {}); // it left
    if (url === "/endless") await new Promise((done) => visitor.once("response", done));
    await waitFor("the dev server to be asked", () => existsSync(path.join(app, "asked")));
    visitor.destroy();
    await waitFor("the dev server to be left", () => existsSync(path.join(app, "left")));
    assert.equal((await get("/")).status, 200);
  });
}

test("fails and leaves nothing running when the dev server never starts", async () => {
  const port = await freePort();
  const { code, stderr } = await run("start", "a", "--live", "echo broken >&2; exit 1", "--port", String(port));
  assert.equal(code, 1);
  assert.match(stderr, /broken/);
  assert.equal(await answers(port), false);
  assert.equal(await answers(FIRST_PORT), false);
});

// The wait can be long, and whatever runs the command may give up on it first
test("a start that was interrupted can still be stopped", async () => {
  const port = await freePort();
  const args = [SCRIPT, "start", "a", "--live", "sleep 60", "--port", String(port)];
  const starting = execFile("node", args, { env, cwd: app });
  await waitFor(`the sandbox on port ${FIRST_PORT}`, () => answers(FIRST_PORT));
  starting.kill();
  await run("stop", "a");
  assert.equal(await answers(FIRST_PORT), false);
});

test("a start that was replaced while it waited leaves the newer one alone", async (t) => {
  env.SANDBOX_URLS = env.SANDBOX_URLS.split(",")[0]; // so that both need the same address
  writeFileSync(path.join(folder, "hold.cjs"), HOLD_START);
  const options = { env: { ...env, NODE_OPTIONS: `--require "${path.join(folder, "hold.cjs")}"` }, cwd: app };
  const args = [SCRIPT, "start", "a", "--live", "sleep 60", "--port", String(await freePort())];
  const older = new Promise((done) => execFile("node", args, options, (error, _, stderr) => done({ code: error?.code, stderr })));
  await waitFor(`the sandbox on port ${FIRST_PORT}`, () => answers(FIRST_PORT));
  writeFileSync(path.join(app, "hold"), "");

  const port = String(await freePort());
  const newer = await run("start", "b", "--live", devServer(port), "--port", port);
  const { pid } = await (await get("/__sandbox")).json();
  t.after(() => isRunning(pid) && process.kill(pid));
  rmSync(path.join(app, "hold"));

  const { code, stderr } = await older;
  assert.equal(newer.code, 0, newer.stderr);
  assert.equal(code, 1);
  assert.match((await run("list")).stdout, /^b /);
  assert.match(stderr, /newer start replaced/);
  await run("stop", "b");
  assert.equal(await answers(FIRST_PORT), false);
});

test("a start ends an older sandbox that lost its record", async (t) => {
  const port = await startLive();
  const { pid } = await (await get("/__sandbox")).json();
  t.after(() => isRunning(pid) && process.kill(pid));
  rmSync(path.join(env.SANDBOX_STATE, "0.json"));
  const { code, stderr } = await run("start", "a", "--live", devServer(port), "--port", String(port));
  assert.equal(code, 0, stderr);
  assert.equal(isRunning(pid), false);
});

const isRunning = (pid) => {
  try {
    return process.kill(pid, 0);
  } catch {
    return false;
  }
};

test("stop ends the dev server and what it started", async () => {
  const port = await freePort();
  const { code, stderr } = await run("start", "a", "--live", devServer(port, "parent.mjs"), "--port", String(port));
  assert.equal(code, 0, stderr);
  const pids = JSON.parse(readFileSync(path.join(app, "pids.json"), "utf8"));
  assert.deepEqual(pids.map(isRunning), [true, true]);
  await run("stop", "a");
  await new Promise((done) => setTimeout(done, 200)); // for the system to clear them away
  assert.deepEqual(pids.map(isRunning), [false, false]);
});

// Like a restart: the sandbox and its dev server are gone, and only the files are left
async function crash() {
  const { pid } = await (await get("/__sandbox")).json();
  process.kill(pid);
  await waitFor("the sandbox to go", () => get("/").then(() => false, () => true));
}

test("restore starts the dev server again", async () => {
  const port = await startLive();
  await crash();
  assert.equal(await answers(port), false);
  const { stderr } = await run("restore");
  assert.match(stderr, /Restored a/);
  assert.match(await (await get("/?sandbox=a")).text(), new RegExp(`host: localhost:${port}`));
});

// Another program on the sandbox's port, until the test ends
async function occupy(t, onConnection) {
  const server = net.createServer(onConnection);
  await new Promise((done) => server.listen(FIRST_PORT, "127.0.0.1", done));
  t.after(() => server.close());
  return server;
}

const startBuild = (branch) => {
  writeFileSync(path.join(app, "index.html"), "<h1>app</h1>");
  return run("start", branch, "--dir", app);
};

test("a program that never answers on the sandbox's port doesn't hang a start", async (t) => {
  await occupy(t, (socket) => {
    const hangUp = setTimeout(() => socket.destroy(), 15_000);
    socket.on("close", () => clearTimeout(hangUp)).on("error", () => {});
  });
  const began = Date.now();
  const { code, stderr } = await startBuild("a");
  assert.equal(code, 1);
  assert.match(stderr, new RegExp(`^Something else is using port ${FIRST_PORT}$`, "m"));
  assert.ok(Date.now() - began < 12_000, `It took ${Date.now() - began} ms`);
});

test("a start that finds its port taken keeps the record of a crashed sandbox", async (t) => {
  await startBuild("a");
  await crash();
  const other = await occupy(t, (socket) => socket.destroy());
  const { code, stderr } = await startBuild("b");
  assert.equal(code, 1, stderr);
  assert.match(stderr, /Something else is using port/);
  await new Promise((done) => other.close(done));
  assert.match((await run("restore")).stderr, /Restored a/);
});

test("restore forgets a live sandbox whose folder is gone", async () => {
  await startLive();
  await crash();
  rmSync(app, { recursive: true });
  assert.match((await run("restore")).stderr, /folder of a is gone/);
  assert.equal(existsSync(path.join(env.SANDBOX_STATE, "0.json")), false);
});

// Or every visit would make the sandbox call itself, without end
test("refuses to lead visitors to a sandbox's own port, and stops nothing", async () => {
  const port = String(await startLive());
  const own = String(FIRST_PORT);
  for (const ports of [["--port", own], ["--port", port, "--api", own], ["--port", port, "--route", `/game=${own}`]]) {
    const { code, stderr } = await run("start", "a", "--live", "true", ...ports);
    assert.equal(code, 2, stderr);
    assert.match(stderr, new RegExp(`${own}.* visitors .*${ports.at(-2)}`));
  }
  assert.equal((await get("/")).status, 200);
});

test("refuses a live preview without a port, or with --dir", async () => {
  for (const args of [
    ["--live", "true"],
    ["--live", "true", "--port", "5000", "--dir", "."],
    ["--live", "true", "--port", "5000", "--route", "game=2567"],
    ["--dir", ".", "--route", "/game=2567"],
  ]) {
    const { code, stderr } = await run("start", "a", ...args);
    assert.equal(code, 2, `${args.join(" ")}: ${stderr}`);
  }
});
