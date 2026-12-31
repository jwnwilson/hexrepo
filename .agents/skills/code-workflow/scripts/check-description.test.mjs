// node --test .agents/skills/code-workflow/scripts/check-description.test.mjs
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";

const SCRIPT = path.join(import.meta.dirname, "check-description.mjs");
const SKILL = path.join(import.meta.dirname, "../SKILL.md");
const LINK = "https://agents.example.com/conversations/1";
const FENCE = "```";

const check = (input) => {
  const { status, stderr } = spawnSync(process.execPath, [SCRIPT], { input, encoding: "utf8" });
  return { status, stderr };
};
const describe = ({ conversation = LINK, tryIt = "https://sandbox.example.com" }) =>
  `## What changed\nA filter.\n\n## Conversation\n${conversation}\n\n## Try it\n${tryIt}\n\n## See it\nhttps://image.example.com`;

for (const [name, parts] of Object.entries({
  "web links": {},
  "a desktop link": { conversation: "`claude://claude.ai/epitaxy/local_1`" },
  "a terminal conversation": { conversation: "`claude --resume 1a2b`, only on that computer" },
  "a conversation that can't be found": { conversation: "No link: the script found 2 conversations" },
  "commands instead of an address": { tryIt: `Run this:\n${FENCE}bash\n## start it\npnpm dev\n${FENCE}` },
  "nothing to open": { tryIt: "Nothing to open: documentation only" },
  "reasons in the skill's own quotes": { conversation: "`No link: it found 2`", tryIt: '"Nothing to open: CI"' },
  "a reason in bold after another line": { tryIt: "It has no screen.\n\n- **Nothing to open:** CI" },
  "backticks that open and close on one line": { conversation: `${FENCE}claude --resume 1a2b${FENCE}` },
})) {
  test(`accepts ${name}`, () => assert.equal(check(describe(parts)).status, 0));
}

for (const [name, parts, wrong] of [
  ["a conversation without a link", { conversation: "Made in OpenHands" }, "Conversation"],
  ["a skipped sandbox", { tryIt: "No sandbox: it needs Notion" }, "Try it"],
  ["an exemption without a reason", { tryIt: "Nothing to open:" }, "Try it"],
  ["a section with only a hidden comment", { tryIt: "<!-- https://sandbox.example.com -->" }, "Try it"],
  ["an empty block of commands", { tryIt: `${FENCE}\n\n${FENCE}` }, "Try it"],
]) {
  test(`refuses ${name}`, () => {
    const { status, stderr } = check(describe(parts));
    assert.equal(status, 1);
    assert.match(stderr, new RegExp(`## ${wrong}`));
  });
}

test("names every missing section, and ignores headings inside code", () => {
  const { status, stderr } = check(`${FENCE}\n## Conversation\n${LINK}\n${FENCE}`);
  assert.equal(status, 1);
  assert.match(stderr, /## Conversation[^]*## Try it/);
});

test("accepts the line endings of GitHub's editor", () => {
  assert.equal(check(describe({}).replaceAll("\n", "\r\n")).status, 0);
});

test("refuses the skill's template until both sections are filled in", () => {
  const template = readFileSync(SKILL, "utf8").match(/```markdown\n([^]*?)```/)[1];
  const { status, stderr } = check(template);
  assert.equal(status, 1);
  assert.match(stderr, /## Conversation[^]*## Try it/);
});
