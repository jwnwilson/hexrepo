// The rules for when a sandbox may be cleaned and given to the next job.
import assert from "node:assert/strict";
import { it } from "node:test";
import {
	cleaned,
	isRestarting,
	NEW,
	needsCheck,
	next,
	QUIET_MS,
	RESTART_MS,
	type Remembered,
	TAKEN,
} from "../occupancy.ts";

const T0 = 1_800_000_000_000;
const BUSY = { sessions: ["s1"], isReachable: true };
const QUIET = { sessions: [], isReachable: true };
const LOST = { sessions: [], isReachable: false };
const USED: Remembered = { isDirty: true, quietSince: null, isCleaning: false };

it("a sandbox with a session is in use, and remembers it", () => {
	assert.deepEqual(next(BUSY, NEW, T0), { state: "in_use", remember: USED, shouldClean: false });
	// Also while it can't be reached: the job's files are there when it comes back
	const lost = next({ ...BUSY, isReachable: false }, NEW, T0);
	assert.deepEqual(lost, { state: "unreachable", remember: USED, shouldClean: false });
});

it("an archived session leaves ten minutes to come back", () => {
	const archived = next(QUIET, USED, T0);
	assert.equal(archived.state, "in_use");
	const almost = next(QUIET, archived.remember, T0 + QUIET_MS - 1000);
	assert.deepEqual([almost.state, almost.shouldClean], ["in_use", false]);
	const over = next(QUIET, almost.remember, T0 + QUIET_MS);
	assert.deepEqual([over.state, over.shouldClean], ["cleaning", true]);
});

it("a session that returns in time cancels it", () => {
	const { remember } = next(QUIET, USED, T0);
	assert.equal(next(BUSY, remember, T0 + QUIET_MS).remember.quietSince, null);
	// Also once the cleaning began
	const begun = next(QUIET, remember, T0 + QUIET_MS);
	assert.deepEqual(next(BUSY, begun.remember, T0 + QUIET_MS), { state: "in_use", remember: USED, shouldClean: false });
});

it("only a clean one is free", () => {
	const states = [0, 1, QUIET_MS, 100 * QUIET_MS].map(
		(waited) => next(QUIET, { ...USED, quietSince: T0 }, T0 + waited).state,
	);
	assert.ok(!states.includes("free"), states.join());
});

it("one that can't be reached is neither free nor cleaned", () => {
	const due = { ...USED, quietSince: T0 };
	for (const remembered of [NEW, USED, due, { ...due, isCleaning: true }]) {
		assert.deepEqual(next(LOST, remembered, T0 + QUIET_MS), {
			state: "unreachable",
			remember: remembered,
			shouldClean: false,
		});
	}
});

it("a failed cleaning is tried again", () => {
	const { remember } = next(QUIET, { ...USED, quietSince: T0 }, T0 + QUIET_MS);
	// As it is read back after a restart
	const again = next(QUIET, JSON.parse(JSON.stringify(remember)), T0 + QUIET_MS + 1);
	assert.deepEqual([again.state, again.shouldClean], ["cleaning", true]);
});

it("a cleaned one is free once it has restarted, answers and is checked", () => {
	const restarting = cleaned(T0);
	const back = T0 + RESTART_MS;
	// Its old SSH server still answers for a moment
	assert.deepEqual([needsCheck(restarting, back - 1), needsCheck(restarting, back)], [false, true]);
	const waits = { state: "cleaning", remember: restarting, shouldClean: false };
	assert.deepEqual(next({ ...QUIET, isClean: true }, restarting, back - 1), waits);
	assert.deepEqual(next(LOST, restarting, back), waits);
	assert.deepEqual(next(QUIET, restarting, back), waits);
	const free = { state: "free", remember: NEW, shouldClean: false };
	assert.deepEqual(next({ ...QUIET, isClean: true }, restarting, back), free);
});

it("only one that has nothing left to clean is restarting", () => {
	const due = next(QUIET, { ...USED, quietSince: T0 }, T0 + QUIET_MS).remember;
	assert.deepEqual([cleaned(T0), due, TAKEN, USED, NEW].map(isRestarting), [true, false, false, false, false]);
});

it("one that isn't clean after its restart is cleaned again", () => {
	const found = next({ ...QUIET, isClean: false }, cleaned(T0), T0 + RESTART_MS);
	assert.deepEqual([found.state, found.shouldClean, found.remember.isDirty], ["cleaning", true, true]);
	assert.equal(needsCheck(found.remember, T0 + 2 * RESTART_MS), false);
});

it("a new sandbox starts as free", () => {
	assert.deepEqual(next(QUIET, NEW, T0), { state: "free", remember: NEW, shouldClean: false });
});
