// Rui Carmo's Goals and Images in a real Pi Roam, as an agent meets them.
import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { afterEach, it } from "node:test";
import { withTicks } from "@earendil-works/pi-roam/v1";
import { callAnswer } from "@earendil-works/pi-roam/v1/testing";
import { SessionGoal } from "rcarmo-plugins/plugins/goals/contract.ts";
import { sessionFor } from "../sessions.ts";
import { eventually, rcarmo, startWorld, type World } from "./world.ts";

const SVG =
	'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20" fill="red"/></svg>';
/** Where a PNG says how wide it is. */
const PNG_WIDTH_AT = 16;

let world: World | undefined;
afterEach(() => world?.close());

/** Has an agent run the code in a folder with a picture, and answers what the code left in `answer.json`. */
async function runInAgent(code: string): Promise<{ readonly folder: string; readonly answer: unknown }> {
	const keep = 'await tools.bash({ command: "cat > answer.json <<\'END\'\\n" + JSON.stringify(answer) + "\\nEND" });';
	world = await startWorld([callAnswer("codemode", { code: `${code}\n${keep}` }), "Done"], [await rcarmo()]);
	const { folder } = world;
	await writeFile(join(folder, "logo.svg"), SVG);
	await world.ask({ ask: "start", conversation: "c1", folder, text: "Go", title: "Logo", project: "Hexrepo" });
	assert.deepEqual(await world.ended("c1"), { ok: "finished" });
	return { folder, answer: JSON.parse(await readFile(join(folder, "answer.json"), "utf8")) };
}

it("lets no agent give itself a goal, which would keep it running, but lets it read one", async () => {
	const { answer } = await runInAgent(`
		const refused = await tools.rcarmo__goals__goal__set({ objective: "Go on" }).then(() => "", String);
		const goal = await tools.rcarmo__goals__goal__read({});
		const answer = { refused, status: goal.status, objective: goal.objective };`);

	const { refused, ...goal } = answer as { refused: string };
	assert.deepEqual(goal, { status: "idle", objective: "" });
	// An agent that only marks its note as active loses it, unless it hears how to write it
	assert.match(refused, /Only people.*without a status/);
});

it("turns an SVG into a PNG for an agent", async () => {
	const { folder } = await runInAgent(`
		const answer = await tools.rcarmo__images__tools__process(
			{ action: "svg_render", input: "logo.svg", output: "logo.png", width: 80, height: 40 });`);

	const png = await readFile(join(folder, "logo.png"));
	assert.equal(png.readUInt32BE(PNG_WIDTH_AT), 80);
});

it("carries a goal past three turns while the agent finishes steps of its plan", async () => {
	const steps = ["Look", "Write", "Test", "Tidy", "Show"];
	const finish = (step: string) =>
		callAnswer("codemode", {
			code: `await tools.rcarmo__plan__patch({ patches: [{ operation: "update", match: ${JSON.stringify(step)}, status: "completed" }] });`,
		});
	const plan = JSON.stringify({ plan: steps.map((step) => ({ step, status: "pending" })) });
	const script = [
		callAnswer("codemode", { code: `await tools.rcarmo__plan__update(${plan});` }),
		"Planned",
		...steps.flatMap((step) => [finish(step), `${step}: done`]),
	];
	world = await startWorld(script, [await rcarmo()]);
	const { folder, root } = world;
	await world.ask({ ask: "start", conversation: "c1", folder, text: "Plan it", title: "Footer", project: "Hexrepo" });
	assert.deepEqual(await world.ended("c1"), { ok: "finished" });

	await root(async (ctx) => {
		const session = (await sessionFor("c1", ctx))!;
		const goal = withTicks(await ctx.get(SessionGoal, { session }), "send")!;
		await goal.setGoal({ objective: "Follow the plan", maxTurns: 12 }, ctx);
	});
	const ended = await eventually(() =>
		root(async (ctx) => {
			const goal = withTicks(await ctx.get(SessionGoal, { session: (await sessionFor("c1", ctx))! }), "read")!;
			const now = await goal.readGoal({}, ctx);
			assert.notEqual(now.status, "active");
			return now;
		}),
	);
	assert.deepEqual([ended.status, ended.turnsUsed], ["complete", steps.length]);
});
