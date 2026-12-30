// node --test .agents/skills/code-workflow/scripts/sandbox.test.mjs
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, beforeEach, afterEach, test } from "node:test";

const SCRIPT = path.join(import.meta.dirname, "sandbox.mjs");
const FIRST_PORT = 18101;
let login, api, loginStatus, folder, env;

const listen = (handler) =>
  new Promise((done) => {
    const server = http.createServer(handler);
    server.listen(0, "127.0.0.1", () => done(server));
  });

before(async () => {
  login = await listen((_, res) => res.writeHead(loginStatus, { location: "https://login.example" }).end());
  api = await listen((req, res) => {
    res.setHeader("content-type", "application/json");
    res.end(JSON.stringify({ url: req.url, ...req.headers }));
  });
});
after(() => [login, api].forEach((server) => server.close()));

beforeEach(() => {
  loginStatus = 302;
  folder = mkdtempSync(path.join(tmpdir(), "sandbox-test-"));
  mkdirSync(path.join(folder, "dist"));
  writeFileSync(path.join(folder, "dist/index.html"), "<h1>app</h1>");
  writeFileSync(path.join(folder, "dist/sw.js"), "worker");
  writeFileSync(path.join(folder, "secret.txt"), "secret");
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
  await run("stop", "b");
  await run("stop", "c");
  rmSync(folder, { recursive: true });
});

const run = (...args) =>
  new Promise((done) =>
    execFile("node", [SCRIPT, ...args], { env }, (error, stdout, stderr) =>
      done({ code: error?.code ?? 0, stdout: stdout.trim(), stderr }),
    ),
  );
const start = (name, ...more) => run("start", name, "--dir", path.join(folder, "dist"), ...more);
const get = (url, options, slot = 0) => fetch(`http://127.0.0.1:${FIRST_PORT + slot}${url}`, options);

test("serves the build, with the app's own routes falling back to its page", async () => {
  const { code, stdout, stderr } = await start("a");
  assert.equal(code, 0, stderr);
  assert.match(stdout, /\/one\/\?sandbox=a$/);
  assert.match(await (await get("/")).text(), /app/);
  assert.match(await (await get("/some/route")).text(), /app/);
  assert.equal((await get("/missing.png")).status, 404);
});

test("never serves files outside the build", async () => {
  await start("a");
  const status = await new Promise((done) =>
    http.get({ port: FIRST_PORT, path: "/..%2fsecret.txt" }, (res) => done(res.statusCode)),
  );
  assert.equal(status, 404);
});

test("an offline worker can't keep showing an older sandbox", async () => {
  await start("a");
  assert.equal((await get("/sw.js")).status, 404);
  assert.equal(await (await get("/registerSW.js")).text(), "");
  assert.equal((await get("/")).headers.get("cache-control"), "no-store");
});

test("passes API calls to the backend as local ones, without the login's cookie", async () => {
  const port = api.address().port;
  await start("a", "--api", String(port));
  const headers = { cookie: "__Host-sandbox=x; __Host-sandbox_1=y; mine=z", origin: "https://sandbox.example" };
  const seen = await (await get("/api/v1/health?x=1", { headers })).json();
  assert.equal(seen.url, "/api/v1/health?x=1");
  assert.equal(seen.host, `localhost:${port}`);
  assert.equal(seen.origin, `http://localhost:${port}`);
  assert.equal(seen.cookie, "mine=z");
});

test("a third sandbox replaces the oldest, whose link then says so", async () => {
  await start("a");
  await start("b");
  await start("a"); // updating keeps its address
  assert.match((await run("list")).stdout, /a .*\n?.*b /s);
  const { stdout } = await start("c");
  assert.match(stdout, /\/two\/\?sandbox=c$/);
  const old = await get("/?sandbox=b", {}, 1);
  assert.equal(old.status, 410);
  assert.match(await old.text(), /replaced/);
});

test("stops at once if the address answers without a login", async () => {
  loginStatus = 200;
  const { code, stderr } = await start("a");
  assert.equal(code, 1);
  assert.match(stderr, /without a login/);
  await assert.rejects(get("/"));
});

test("keeps running when the network rules hide its own address", async () => {
  env.SANDBOX_URLS = "http://127.0.0.1:1/one";
  const { code, stdout, stderr } = await start("a");
  assert.equal(code, 0, stderr);
  assert.match(stdout, /\/one\/\?sandbox=a$/);
  assert.match(stderr, /normal/);
  assert.match(await (await get("/")).text(), /app/);
});

test("stops when the address leads to an error instead of the login", async () => {
  loginStatus = 500;
  assert.equal((await start("a")).code, 1);
  await assert.rejects(get("/"));
});

// Like a restart: the sandbox is gone, and only the files are left
async function crash(slot = 0) {
  const { pid } = await (await get("/__sandbox", {}, slot)).json();
  process.kill(pid);
  while (await get("/", {}, slot).then(() => true, () => false));
}

test("comes back at the same address after a restart, without its clone", async () => {
  await start("a");
  await start("b");
  await crash(0);
  await crash(1);
  assert.equal((await run("list")).stdout, "");

  const copy = path.join(env.SANDBOX_STATE, "sandbox.mjs");
  assert.equal(readFileSync(copy, "utf8"), readFileSync(SCRIPT, "utf8"));
  await new Promise((done) => execFile("node", [copy, "restore"], { env }, done));

  assert.equal((await get("/?sandbox=a")).status, 200);
  assert.equal((await get("/?sandbox=b", {}, 1)).status, 200);
});

test("a restored sandbox still stops if the address answers without a login", async () => {
  await start("a");
  await crash();
  loginStatus = 200;
  assert.match((await run("restore")).stderr, /without a login/);
  await assert.rejects(get("/"));
});

test("forgets a sandbox whose build is gone, and leaves running ones alone", async () => {
  await start("a");
  const { pid } = await (await get("/__sandbox")).json();
  await start("b");
  await crash(1);
  rmSync(path.join(folder, "dist"), { recursive: true });
  assert.match((await run("restore")).stderr, /build of b is gone/);
  await assert.rejects(get("/", {}, 1));
  assert.equal((await (await get("/__sandbox")).json()).pid, pid);
  assert.equal((await get("/")).status, 404);
});

test("never stops a process that isn't its sandbox", async () => {
  await start("a");
  await crash();
  const record = path.join(env.SANDBOX_STATE, "0.json");
  writeFileSync(record, JSON.stringify({ ...JSON.parse(readFileSync(record, "utf8")), pid: process.pid }));
  await run("stop", "a"); // would end this test run
  assert.equal((await start("b")).code, 0);
});

test("fails when the backend isn't running", async () => {
  const { code, stderr } = await start("a", "--api", "1");
  assert.equal(code, 1);
  assert.match(stderr, /port 1/);
});

test("says so where there is no sandbox hosting", async () => {
  delete env.SANDBOX_URLS;
  const { code, stderr } = await start("a");
  assert.equal(code, 3);
  assert.match(stderr, /Not checked/);
});
