// What an agent hears about a sandbox that it can't use.
import assert from "node:assert/strict";
import { it } from "node:test";
import { noMachine, refusal, usesMachine } from "../sandbox-gate.ts";

const TAKEN = { granted: false, sandbox: "sandbox-0", reason: "in_use" } as const;

it("asks about every tool but those that only reach Pi Roam", () => {
	const asked = ["bash", "read", "write", "edit", "terminal", "rcarmo__images__tools__process", "a_new_tool"];
	assert.deepEqual(asked.filter(usesMachine), asked);
	// Or a refused agent couldn't move to another sandbox, or end a goal that keeps starting it
	const free = [
		"codemode",
		"pi__sessions__session__configure",
		"pi__things__workspace__things",
		"rcarmo__goals__goal__stop",
		"rcarmo__plan__patch",
	];
	assert.deepEqual(free.filter(usesMachine), []);
});

it("names a free sandbox, or says to stop", () => {
	const moves = refusal({ ...TAKEN, free: [{ name: "sandbox-1", machine: "m1" as never }] });
	assert.match(moves, /Another session is using sandbox-0.*sandbox-1 is free.*"machine":"m1"/);
	const again = refusal({ ...TAKEN, reason: "taken", free: [{ name: "sandbox-0", machine: "m0" as never }] });
	assert.match(again, /The owner took sandbox-0.*~\/.set-aside.*It is clean and free again/);
	const stops = refusal({ ...TAKEN, reason: "cleaning", free: [] });
	assert.match(stops, /sandbox-0 is being cleaned.*no other sandbox is free. Stop here/);
});

it("names a free sandbox to an agent without a machine, or says to stop", () => {
	assert.match(
		noMachine([{ name: "sandbox-1", machine: "m1" as never }]),
		/no machine.*sandbox-1 is free.*"machine":"m1"/,
	);
	assert.match(noMachine([]), /no machine.*No sandbox is free. Stop here/);
});
