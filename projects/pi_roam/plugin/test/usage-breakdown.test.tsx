import assert from "node:assert/strict";
import { it } from "node:test";
import { componentPage } from "@earendil-works/pi-roam/v1/testing/component";
import { fireEvent, waitFor } from "@testing-library/dom";
import type { UsageRow } from "../contract.ts";
import { BreakdownCard } from "../usage-breakdown.tsx";

const SHOP = { kind: "known", id: "p1", name: "Shop" } as const;
const SAM = { kind: "person", id: "a", name: "Sam" } as const;
const NAME = '<img src="x" onerror="alert(1)">';
const MAP: UsageRow = {
	session: "s1",
	name: NAME,
	isOpen: true,
	project: SHOP,
	starter: SAM,
	model: "anthropic/opus",
	tokens: 1500,
	cost: 3,
};
const ROWS: readonly UsageRow[] = [
	MAP,
	{ ...MAP, session: "s2", name: "HEX-1", isOpen: false, starter: { kind: "task" }, model: "openai/gpt", cost: 1 },
	{ ...MAP, session: "s3", isOpen: false, project: { kind: "none" }, tokens: 0, cost: 4 },
	{
		...MAP,
		session: "s4",
		isOpen: false,
		project: { kind: "unknown" },
		starter: { kind: "unknown" },
		tokens: 0,
		cost: 2,
	},
];
const days = { days: 7, onDays: () => assert.fail("Nobody chose another period") } as const;
/** In small letters, because some languages write 3K and some 3k. */
const lines = () =>
	[...document.querySelectorAll("tbody tr, tfoot tr")].map((row) =>
		[...row.children]
			.map(({ textContent }) => textContent)
			.join(" | ")
			.toLowerCase(),
	);

it("shows each group's use, and narrows it to a project and a person", async () => {
	const page = await componentPage({ as: "owner" });
	page.render(<BreakdownCard {...days} rows={ROWS} />);
	await page.screen.findByRole("table");

	assert.deepEqual(lines(), [
		"shop | 3k | $4.00 | 40%",
		"no project | 0 | $4.00 | 40%",
		"archived or deleted earlier | 0 | $2.00 | 20%",
		"total | 3k | $10.00 | 100%",
	]);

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
});

it("links only to sessions that open, and shows a name as text", async () => {
	const page = await componentPage({ as: "owner" });
	const many = Array.from({ length: 20 }, (_none, index) => ({
		...MAP,
		session: `more${index}`,
		name: "More",
		cost: 0,
	}));
	page.render(<BreakdownCard {...days} rows={[...ROWS, ...many.map((row) => ({ ...row, isOpen: false }))]} />);

	(await page.screen.findByRole("button", { name: "Session" })).click();

	const link = await page.screen.findByRole("link", { name: NAME });
	assert.match(link.getAttribute("href")!, /s1/);
	assert.equal(page.screen.getAllByRole("link").length, 1);
	assert.equal(document.querySelector("img[src=x]"), null);
	assert.equal(lines().length, 22);
	assert.match(lines()[20]!, /^4 more \| 6k/);
});
