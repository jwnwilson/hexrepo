import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

test("extension.js is what src builds", () => {
  const folder = mkdtempSync(join(tmpdir(), "task-board-"));
  try {
    const file = join(folder, "extension.js");
    execFileSync("npm", ["run", "build", "--silent", "--", `--outfile=${file}`, "--log-level=error"]);
    // OpenHands gets the file in the repo
    const isSame = readFileSync(file, "utf8") === readFileSync("extension.js", "utf8");
    assert.ok(isSame, "Run npm run build and commit extension.js");
  } finally {
    rmSync(folder, { recursive: true });
  }
});
