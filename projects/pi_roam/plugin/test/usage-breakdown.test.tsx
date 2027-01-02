import assert from "node:assert/strict";
import { it } from "node:test";
import { componentPage } from "@earendil-works/pi-roam/v1/testing/component";
import { fireEvent, waitFor } from "@testing-library/dom";
import type { Breakdown, UsageRow } from "../contract.ts";
import { BreakdownCard } from "../usage-breakdown.tsx";

const SHOP = { kind: "known", id: "p1", name: "Shop" } as const;
const SAM = { kind: "person", id: "a", name: "Sam" } as const;
const NAME = '<img src="x" onerror="alert(1)">';
const DAY = {
	day: "2027-01-30",
	batches: 1,
	cacheBatches: 1,
	input: 1500,
	output: 0,
	cacheRead: 0,
	cacheWrite: 0,
	tokens: 1500,
	cost: 3,
};
const MAP: UsageRow = {
	session: "s1",
	name: NAME,
	isOpen: true,
	project: SHOP,
	starter: SAM,
	model: "anthropic/opus",
	tokens: 1500,
	cost: 3,
	days: [DAY],
};
const ROWS: readonly UsageRow[] = [
	MAP,
	{
		...MAP,
		session: "s2",
		name: "HEX-1",
		isOpen: false,
		starter: { kind: "task" },
		model: "openai/gpt",
		cost: 1,
		days: [{ ...DAY, day: "2027-01-31" }],
	},
	{ ...MAP, session: "s3", isOpen: false, project: { kind: "none" }, tokens: 0, cost: 4, days: [] },
	{
		...MAP,
		session: "s4",
		isOpen: false,
		project: { kind: "unknown" },
		starter: { kind: "unknown" },
		tokens: 0,
		cost: 2,
		days: [],
	},
];
const days = { days: 7, onDays: () => assert.fail("Nobody chose another period") } as const;
const foundOf = (rows: readonly UsageRow[]): Breakdown => ({
	days: 7,
	lastDay: "2027-01-31",
	rows: [...rows],
	misses: [],
});
/** What each bar stands for. */
const bars = () =>
	[...document.querySelectorAll('[data-usage-chart="tokens"] svg [data-usage-segment] title')].map(
		({ textContent }) => textContent,
	);
/** In small letters, because some languages write 3K and some 3k. */
const lines = () =>
	[...document.querySelectorAll("[data-usage-breakdown] :is(tbody, tfoot) tr")].map((row) =>
		[...row.children]
			.map(({ textContent }) => textContent)
			.join(" | ")
			.toLowerCase(),
	);

it("shows each group's use, and narrows the table and the charts to a project and a person", async () => {
	const page = await componentPage({ as: "owner" });
	page.render(<BreakdownCard {...days} found={foundOf(ROWS)} />);
	await page.screen.findByRole("region", { name: "Breakdown" });

	assert.deepEqual(lines(), [
		"shop | 3k | $4.00 | 40%",
		"no project | 0 | $4.00 | 40%",
		"archived or deleted earlier | 0 | $2.00 | 20%",
		"total | 3k | $10.00 | 100%",
	]);
	const [sams, tasks] = ["2027-01-30 · anthropic/opus: 1,500 tokens", "2027-01-31 · openai/gpt: 1,500 tokens"];
	assert.deepEqual(bars(), [sams, tasks]);

	fireEvent.change(page.screen.getByRole("combobox", { name: "Project" }), { target: { value: "known:p1" } });
	(await page.screen.findByRole("button", { name: "Person" })).click();
	await waitFor(() =>
		assert.deepEqual(lines(), [
			"sam | 1.5k | $3.00 | 75%",
			"notion tasks | 1.5k | $1.00 | 25%",
			"total | 3k | $4.00 | 100%",
		]),
	);

	fireEvent.change(page.screen.getByRole("combobox", { name: "Person" }), { target: { value: "task" } });
	(await page.screen.findByRole("button", { name: "Model" })).click();
	await waitFor(() => assert.deepEqual(lines(), ["openai/gpt | 1.5k | $1.00 | 100%", "total | 1.5k | $1.00 | 100%"]));
	assert.deepEqual(bars(), [tasks]);
});

it("links only to sessions that open, and shows a name as text", async () => {
	const page = await componentPage({ as: "owner" });
	const many = Array.from({ length: 20 }, (_none, index) => ({
		...MAP,
		session: `more${index}`,
		name: "More",
		cost: 0,
	}));
	page.render(
		<BreakdownCard {...days} found={foundOf([...ROWS, ...many.map((row) => ({ ...row, isOpen: false }))])} />,
	);

	(await page.screen.findByRole("button", { name: "Session" })).click();

	const link = await page.screen.findByRole("link", { name: NAME });
	assert.match(link.getAttribute("href")!, /s1/);
	assert.equal(page.screen.getAllByRole("link").length, 1);
	assert.equal(document.querySelector("img[src=x]"), null);
	assert.equal(lines().length, 22);
	assert.match(lines()[20]!, /^4 more \| 6k/);
});
