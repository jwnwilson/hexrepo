import assert from "node:assert/strict";
import { it } from "node:test";
import type { UsageRow } from "../contract.ts";
import { chosen, groupsOf, optionsOf } from "../usage-groups.ts";
import { reportOf } from "../usage-report.ts";

const SHOP = { kind: "known", id: "p1", name: "Shop" } as const;
const SAM = { kind: "person", id: "a", name: "Sam" } as const;
const ROW: UsageRow = {
	session: "s1",
	name: "Map",
	isOpen: true,
	project: SHOP,
	starter: SAM,
	model: "anthropic/opus",
	tokens: 100,
	cost: 3,
	days: [],
};
const ROWS: readonly UsageRow[] = [
	ROW,
	{ ...ROW, model: "openai/gpt", tokens: 900, cost: 1 },
	// Another person and another project with the same names
	{ ...ROW, session: "s2", starter: { ...SAM, id: "b" }, project: { ...SHOP, id: "p2" }, cost: 2 },
	{ ...ROW, session: "s3", starter: { kind: "task" }, project: { kind: "none" }, cost: 4 },
];
const costs = (groups: ReturnType<typeof groupsOf>) => groups.map(({ key, cost }) => [key, cost]);

it("adds up each group, the most expensive first, and keeps those with the same name apart", () => {
	const byPerson = groupsOf(ROWS, "person");

	assert.deepEqual(costs(byPerson), [
		["person:a", 4],
		["task", 4],
		["person:b", 2],
	]);
	assert.deepEqual(
		byPerson.map(({ share }) => share),
		[0.4, 0.4, 0.2],
	);
	assert.deepEqual(costs(groupsOf(ROWS, "project")), [
		["known:p1", 4],
		["none", 4],
		["known:p2", 2],
	]);
	assert.deepEqual(costs(groupsOf(ROWS, "session")), [
		["s1", 4],
		["s3", 4],
		["s2", 2],
	]);
});

it("shares out the tokens when nothing has a cost", () => {
	const free = ROWS.map((row) => ({ ...row, cost: 0 }));

	assert.deepEqual(
		groupsOf(free, "model").map(({ key, share }) => [key, share]),
		[
			["openai/gpt", 0.75],
			["anthropic/opus", 0.25],
		],
	);
	assert.deepEqual(groupsOf([{ ...ROW, cost: 0, tokens: 0 }], "model")[0]?.share, 0);
});

it("filters by project and person together, and ignores a choice that is no longer there", () => {
	assert.deepEqual(chosen(ROWS, { project: "known:p1", person: "person:a" }), ROWS.slice(0, 2));
	assert.deepEqual(chosen(ROWS, { project: "known:p1", person: "person:b" }), []);
	assert.deepEqual(chosen(ROWS, { project: "known:gone", person: "" }), ROWS);
	assert.deepEqual(
		optionsOf(ROWS, "project").map(({ key }) => key),
		["known:p1", "known:p2", "none"],
	);
});

it("leaves out the cache misses of unknown sessions once a filter is set, even one that fits every row", () => {
	const miss = { id: "m1", session: "gone", timestamp: 0, provider: "a", model: "b" };
	const tokens = { prevPromptTokens: 0, reBilledTokens: 0, cacheReadTokens: 0, estimatedExtraCost: 0 };
	const found = { days: 7, lastDay: "2027-01-31", rows: [ROW], misses: [{ ...miss, ...tokens }] } as const;
	const missesFor = (project: string) =>
		reportOf({ ...found, rows: [...found.rows], misses: [...found.misses] }, { project, person: "" }).cacheRebills
			.length;

	assert.deepEqual([missesFor(""), missesFor("known:gone"), missesFor("known:p1")], [1, 1, 0]);
});
