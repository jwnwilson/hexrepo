import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { it } from "node:test";
import { fileURLToPath } from "node:url";
import { compile } from "@earendil-works/pi-schema";
import { Listed, Opened } from "../contract.ts";

it("knows every field that the real rules answer with", () => {
	const openhands = fileURLToPath(new URL("../../../openhands", import.meta.url));
	const script = fileURLToPath(new URL("answers.py", import.meta.url));
	const printed = execFileSync("uv", ["run", "--frozen", "--project", openhands, "python", script, openhands]);
	const [list, task] = JSON.parse(printed.toString());

	// The server would refuse the answer, and the board would stay empty
	assert.deepEqual(compile(Listed).errors(list), []);
	assert.deepEqual(compile(Opened).errors(task), []);
	assert.ok("ok" in list && "ok" in task);
});
