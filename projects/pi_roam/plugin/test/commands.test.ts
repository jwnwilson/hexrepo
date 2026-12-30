import assert from "node:assert/strict";
import { it } from "node:test";
import { setTimeout as pause } from "node:timers/promises";
import { boardRunner } from "../commands.ts";

const node = (code: string) => [process.execPath, "-e", code];
const LIMIT_MS = 20_000;

it("gives the program its request on standard input", async () => {
	const echo = `process.stdin.once("data", (line) => console.log(JSON.stringify({ ok: [JSON.parse(line), process.argv.length] })))`;
	const run = boardRunner(node(echo), { limitMs: LIMIT_MS, log: assert.fail });

	assert.deepEqual(await run({ do: "reply", text: "Hi\n🎉" }), { ok: [{ do: "reply", text: "Hi\n🎉" }, 1] });
});

it("ends a program that takes too long, with what it started", async () => {
	const lines: string[] = [];
	const stuck = `const { pid } = require("node:child_process").spawn("sleep", ["60"], { stdio: "inherit" });
		console.error(pid); setTimeout(() => {}, 60_000)`;
	const run = boardRunner(node(stuck), { limitMs: 1_000, log: (line) => lines.push(line) });

	assert.equal(((await run({})) as { error: string }).error, "unavailable");
	await pause(100);
	const child = Number(lines[0]);
	assert.ok(child > 0);
	assert.throws(() => process.kill(child, 0), { code: "ESRCH" });
});

for (const [name, command] of [
	["fails", node(`console.log("private"); process.exit(1)`)],
	["says nothing", node("")],
	["says something else", node(`console.log('["private"]')`)],
	["does not exist", ["no-such-program"]],
] as const) {
	it(`never throws when the program ${name}`, async () => {
		const lines: string[] = [];
		const run = boardRunner(command, { limitMs: LIMIT_MS, log: (line) => lines.push(line) });

		assert.equal(((await run({})) as { error: string }).error, "unavailable");
		assert.equal(lines.length, 1);
		assert.doesNotMatch(lines.join(), /private/);
	});
}
