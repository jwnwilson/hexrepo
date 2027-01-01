import assert from "node:assert/strict";
import { it } from "node:test";
import { type ComponentPage, componentPage } from "@earendil-works/pi-roam/v1/testing/component";
import type { HomeTile } from "@earendil-works/pi-roam/v1/web/home";
import { fireEvent, waitFor } from "@testing-library/dom";
import { BoardPage } from "../board.tsx";
import { newMemory } from "../board-page.js";
import { BoardTile } from "../web.tsx";
import { standIn } from "./stand-in.ts";

const board = () => document.querySelector<HTMLElement>(".task-board")!;
const address = (task: string | null) => `/board/${task ?? ""}`;
const findCard = (page: ComponentPage) => page.screen.findByRole("link", { name: /Shorten the footer/ });

it("shows OpenHands' board, with links inside Pi Roam", async () => {
	const page = await componentPage({ as: "owner" });
	const { asked, ask } = standIn();
	page.render(<BoardPage address={address} ask={ask} task={null} memory={newMemory()} />);

	assert.equal((await findCard(page)).getAttribute("href"), "/board/a");
	assert.deepEqual(asked, [{ do: "list", closed: false }]);
});

it("keeps what was typed while the owner looks at the board", async () => {
	const page = await componentPage({ as: "owner" });
	const { ask } = standIn();
	const memory = newMemory();
	const reply = () => page.screen.findByRole<HTMLTextAreaElement>("textbox", { name: "Reply" });

	page.render(<BoardPage address={address} ask={ask} task="a" memory={memory} />);
	fireEvent.input(await reply(), { target: { value: "The blue one" } });
	page.render(<BoardPage address={address} ask={ask} task={null} memory={memory} />);
	await waitFor(() => assert.equal(document.querySelector("dialog"), null));
	page.render(<BoardPage address={address} ask={ask} task="a" memory={memory} />);

	assert.equal((await reply()).value, "The blue one");
});

it("has its styles, in the theme that Pi Roam shows", async () => {
	const page = await componentPage({ as: "owner" });
	page.render(<BoardPage address={address} ask={standIn().ask} task={null} memory={newMemory()} />);
	await findCard(page);
	const colours = (scheme: string) => {
		document.documentElement.dataset.colorScheme = scheme;
		const { color, padding } = getComputedStyle(board());
		return { color, padding, ground: getComputedStyle(board().parentElement!).backgroundColor };
	};

	const dark = { color: "rgb(236, 236, 236)", padding: "20px", ground: "rgb(24, 24, 24)" };
	assert.deepEqual(colours("dark"), dark);
	assert.deepEqual(colours("light"), { ...dark, color: "rgb(44, 44, 44)", ground: "rgb(255, 255, 255)" });
});

for (const [who, options, expected] of [
	["the owner", { as: "owner" }, "/at/w/ID/t/ID?app=pi.coding.app"],
	["nobody else", {}, undefined],
] as const) {
	it(`shows the tile to ${who}`, async () => {
		const page = await componentPage(options);
		const told: (HomeTile | null)[] = [];
		page.render(<BoardTile onTile={(tile) => told.push(tile)} />);

		await waitFor(() => assert.ok(told.length > 0));
		if (expected !== undefined) await waitFor(() => assert.ok(told.at(-1)));
		await page.loaded();
		assert.equal(told.at(-1)?.path.replace(/01[\w-]+/g, "ID"), expected);
	});
}
