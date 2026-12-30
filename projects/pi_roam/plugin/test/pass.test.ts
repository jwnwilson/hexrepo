import assert from "node:assert/strict";
import { mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { it } from "node:test";
import { keepRunning, runPass } from "../pass.ts";
import { eventually } from "./world.ts";

const never = new AbortController().signal;
const node = (code: string) => [process.execPath, "-e", code];
const newFolder = () => mkdtemp(join(tmpdir(), "agent-pass-"));

function isAlive(pid: number): boolean {
	try {
		process.kill(pid, 0);
		return true;
	} catch {
		return false;
	}
}

it("answers each question in turn and passes the log on", async () => {
	const asked: unknown[] = [];
	const logged: string[] = [];
	const program = node(`
		const lines = require("node:readline").createInterface({ input: process.stdin });
		const questions = ["one", "two"];
		const next = () => questions.length ? console.log(JSON.stringify({ ask: questions.shift() })) : process.exit(3);
		lines.on("line", (line) => { console.error("got " + line); next(); });
		next();
	`);
	const answer = async (question: unknown) => {
		asked.push(question);
		return { ok: `é ${asked.length}` };
	};

	assert.equal(await runPass(program, { answer, log: (line) => logged.push(line) }, never), 3);
	assert.deepEqual(asked, [{ ask: "one" }, { ask: "two" }]);
	assert.deepEqual(logged, ['got {"ok":"é 1"}', 'got {"ok":"é 2"}']);
});

it("doesn't wait for something the program left behind", async () => {
	const program = node(`
		require("node:child_process").spawn("sleep", ["20"], { stdio: ["ignore", "ignore", "inherit"] });
		process.exit(0);
	`);
	const started = Date.now();

	assert.equal(await runPass(program, { answer: async () => ({ ok: null }), log: () => {} }, never), 0);
	assert.ok(Date.now() - started < 10_000);
});

it("ends the program, and what it started, with the plugin", async () => {
	const file = join(await newFolder(), "pids");
	const stop = new AbortController();
	const program = node(`
		const child = require("node:child_process").spawn("sleep", ["60"]);
		require("node:fs").writeFileSync(${JSON.stringify(file)}, process.pid + " " + child.pid);
		setInterval(() => {}, 1000);
	`);
	const pass = runPass(program, { answer: async () => ({ ok: null }), log: () => {} }, stop.signal);
	const pids = await eventually(async () => {
		const found = (await readFile(file, "utf8")).split(" ").map(Number);
		assert.equal(found.length, 2);
		return found;
	});

	stop.abort();
	assert.equal(await pass, null);
	assert.equal(isAlive(pids[0]!), false);
	await eventually(async () => assert.equal(isAlive(pids[1]!), false));
});

it("ends a pass that writes something else, or can't start", async () => {
	const logged: string[] = [];
	const options = { answer: async () => ({ ok: null }), log: (line: string) => logged.push(line) };

	assert.equal(await runPass(node(`console.log("private words"); setInterval(() => {}, 1000)`), options, never), null);
	assert.equal(await runPass(["/no/such/program"], options, never), null);
	assert.equal(logged.length, 2);
	assert.ok(!logged.join().includes("private words"));
});

it("runs nothing until there are settings, and says so once", async () => {
	const folder = await newFolder();
	const settings = join(folder, "NOTION_TOKEN");
	const stop = new AbortController();
	const logged: string[] = [];
	const passes = join(folder, "passes");
	const running = keepRunning(
		{
			command: node(`require("node:fs").appendFileSync(${JSON.stringify(passes)}, "x")`),
			settings,
			pauseMs: 20,
			answer: async () => ({ ok: null }),
			log: (line) => logged.push(line),
		},
		stop.signal,
	);
	await new Promise((resolve) => setTimeout(resolve, 200));
	await assert.rejects(readFile(passes));
	assert.deepEqual(logged, ["No Notion settings, so nothing runs"]);

	await writeFile(settings, "x");
	await eventually(async () => assert.ok((await readFile(passes, "utf8")).length >= 2));
	stop.abort();
	await running;
});
