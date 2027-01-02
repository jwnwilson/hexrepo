import assert from "node:assert/strict";
import { it } from "node:test";
import { startsGoal } from "../goal-gate.ts";

const TOOLS = "rcarmo__goals__";

it("keeps agents from everything that can start a goal, also what a new version adds", () => {
	for (const name of ["goal__set", "goal__resume", "goal__restart"]) {
		assert.ok(startsGoal(`${TOOLS}${name}`, {}), name);
	}
	// A checkpoint can start a paused goal again
	assert.ok(startsGoal(`${TOOLS}goal__checkpoint`, { note: "On", status: "active" }));
});

it("lets agents follow a goal, end it, and use their other tools", () => {
	const allowed = ["goal__read", "goal__pause", "goal__stop", "pane__open", "pane__close", "settings__read"];
	for (const name of [...allowed.map((tool) => `${TOOLS}${tool}`), "bash", "rcarmo__images__tools__process"]) {
		assert.equal(startsGoal(name, {}), false, name);
	}
	for (const args of [{ note: "Half" }, { note: "Done", status: "complete" }, { note: "Stuck", status: "blocked" }]) {
		assert.equal(startsGoal(`${TOOLS}goal__checkpoint`, args), false);
	}
});
