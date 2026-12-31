// node --test .agents/skills/code-workflow/scripts/conversation.test.mjs
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, test } from "node:test";

const SCRIPT = path.join(import.meta.dirname, "conversation.mjs");
const HOST = "https://agents.jwnwilson.co.uk/conversations";
let folder, env;

beforeEach(() => {
  folder = realpathSync(mkdtempSync(path.join(tmpdir(), "conversation-test-")));
  env = { PATH: process.env.PATH, SANDBOX_URLS: "https://one.example", CONVERSATIONS: path.join(folder, "all") };
  save("id-a", "session-a", "work");
  save("id-b", "session-b", "work");
  save("id-c", "session-c", "other");
});
afterEach(() => rmSync(folder, { recursive: true }));

function save(id, session, work, status = "idle") {
  const saved = path.join(folder, "all", id);
  mkdirSync(saved, { recursive: true });
  mkdirSync(path.join(folder, work, "repo"), { recursive: true });
  const state = { id, execution_status: status, agent_state: { acp_session_id: session } };
  writeFileSync(path.join(saved, "base_state.json"), JSON.stringify(state));
  writeFileSync(path.join(saved, "meta.json"), JSON.stringify({ workspace: { working_dir: `${path.join(folder, work)}/` } }));
}

const run = (cwd = "work") =>
  new Promise((done) =>
    execFile(process.execPath, [SCRIPT], { env, cwd: path.join(folder, cwd) }, (error, stdout, stderr) =>
      done({ code: error?.code ?? 0, stdout: stdout.trim(), stderr }),
    ),
  );

test("finds the conversation of this session, even if another one uses the same folder", async () => {
  env.CLAUDE_CODE_SESSION_ID = "session-b";
  assert.equal((await run()).stdout, `${HOST}/id-b`);
});

test("finds it by folder when the session is unknown", async () => {
  assert.equal((await run("other/repo")).stdout, `${HOST}/id-c`);
});

test("prints no link rather than one that may be wrong", async () => {
  const { code, stdout, stderr } = await run();
  assert.notEqual(code, 0);
  assert.equal(stdout, "");
  assert.match(stderr, /2 conversations/);
});

test("tells a branched conversation, which keeps the session, from its original by which one is running", async () => {
  env.CLAUDE_CODE_SESSION_ID = "session-c";
  save("id-d", "session-c", "other", "running");
  assert.equal((await run()).stdout, `${HOST}/id-d`);
  save("id-c", "session-c", "other", "running");
  assert.equal((await run()).stdout, "");
});

test("doesn't guess by folder when its own record may be the one it can't read", async () => {
  writeFileSync(path.join(folder, "all/id-a/base_state.json"), "{");
  env.CLAUDE_CODE_SESSION_ID = "session-a";
  assert.equal((await run()).stdout, "");
});

test("skips a conversation it can't read", async () => {
  writeFileSync(path.join(folder, "all/id-a/base_state.json"), "{");
  env.CLAUDE_CODE_SESSION_ID = "session-b";
  const { stdout, stderr } = await run();
  assert.equal(stdout, `${HOST}/id-b`);
  assert.match(stderr, /id-a/);
});

test("says so outside OpenHands on the cluster", async () => {
  delete env.SANDBOX_URLS;
  const { code, stderr } = await run();
  assert.equal(code, 3);
  assert.match(stderr, /Only OpenHands/);
});
