// The weekly skills review reads Pi Roam's own files, whose format can change with any version.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { dirname, join } from "node:path";
import { it } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { callsAnswer } from "@earendil-works/pi-roam/v1/testing";
import { startWorld } from "./world.ts";

const SCRIPTS = fileURLToPath(new URL("../../../../.agents/skills/improve-skills/scripts", import.meta.url));
const READ = `
import json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import collect
since = datetime.now(timezone.utc) - timedelta(days=1)
found = collect.find_roam_chats(Path(sys.argv[1]), "hexrepo", since)
print(json.dumps([collect.read_chat(path, since, set()) for path in found]))
`;

type Chat = {
	readonly skills: readonly string[];
	readonly messages: readonly { readonly before: string; readonly owner: string }[];
	readonly failures: readonly { readonly command: string; readonly error: string }[];
};

/** Pi Roam keeps `workers` in its data folder, which on a server is one of several. */
async function chatsIn(dataDir: string): Promise<Chat[]> {
	const env = { ...process.env, PYTHONPATH: SCRIPTS, PYTHONDONTWRITEBYTECODE: "1" };
	const { stdout, stderr } = await promisify(execFile)("python3", ["-c", READ, dirname(dataDir)], { env });
	assert.equal(stderr, "");
	return JSON.parse(stdout);
}

it("keeps its chats in the format that the skills review reads", async (t) => {
	const work = callsAnswer([
		{ tool: "bash", args: { command: "cat .agents/skills/k3s/SKILL.md" } },
		{ tool: "codemode", args: { code: 'await tools.bash({ command: "exit 3" });' } },
	]);
	const world = await startWorld([work, "Which footer?", "Done"]);
	t.after(() => world.close());
	const task = { conversation: "c1", folder: join(world.folder, "c1"), title: "Footer", project: "Hexrepo" };
	assert.deepEqual(await world.ask({ ask: "start", ...task, text: "Fix the footer of hexrepo" }), { ok: null });
	assert.deepEqual(await world.ended("c1"), { ok: "finished" });
	assert.deepEqual(await world.ask({ ask: "send", conversation: "c1", text: "The blue one" }), { ok: null });
	assert.deepEqual(await world.ended("c1"), { ok: "finished" });

	const [chat, ...others] = await chatsIn(world.server.dataDir);
	assert.deepEqual(others, []);
	assert.deepEqual(
		chat?.messages.map(({ before, owner }) => [before, owner]),
		[
			["", "Fix the footer of hexrepo"],
			["Which footer?", "The blue one"],
		],
	);
	assert.deepEqual(chat?.skills, ["k3s"]);
	const [missing, inScript] = chat!.failures;
	assert.equal(missing?.command, "cat .agents/skills/k3s/SKILL.md");
	assert.match(missing!.error, /No such file/);
	assert.match(inScript!.command, /exit 3/);
	assert.match(inScript!.error, /code 3/);
});
