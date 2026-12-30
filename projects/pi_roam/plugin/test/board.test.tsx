import assert from "node:assert/strict";
import { it } from "node:test";
import { type ComponentPage, componentPage } from "@earendil-works/pi-roam/v1/testing/component";
import { homePath } from "@earendil-works/pi-roam/v1/web";
import type { HomeTile } from "@earendil-works/pi-roam/v1/web/home";
import { fireEvent, waitFor, within } from "@testing-library/dom";
import { BoardScreen } from "../board-app.tsx";
import { BoardApp } from "../contract.ts";
import { BoardTile } from "../web.tsx";
import { BOARD, card, EVERY_MS, held, LOST, pause, standIn } from "./stand-in.ts";

const LONG_MS = 60_000;

function show(page: ComponentPage, { calls }: ReturnType<typeof standIn>, everyMs = LONG_MS) {
	page.render(<BoardScreen calls={calls} task={null} everyMs={everyMs} />);
}

const column = (page: ComponentPage, name: string) => page.screen.findByRole("region", { name });
const titles = async (page: ComponentPage, name: string) =>
	within(await column(page, name))
		.queryAllByRole("link")
		.map((link) => link.firstChild?.textContent);

async function drag(page: ComponentPage, title: string, to: string): Promise<void> {
	const link = await page.screen.findByRole("link", { name: new RegExp(title) });
	const target = await column(page, to);
	const dataTransfer = new DataTransfer();
	fireEvent.dragStart(link, { dataTransfer });
	await pause(20);
	// The browser only drops where dragging over was accepted
	if (!fireEvent.dragOver(target, { dataTransfer })) fireEvent.drop(target, { dataTransfer });
	fireEvent.dragEnd(link, { dataTransfer });
}

function setHidden(hidden: boolean): void {
	Object.defineProperty(document, "hidden", { configurable: true, value: hidden });
	document.dispatchEvent(new Event("visibilitychange"));
}

it("draws the columns it is given", async () => {
	const page = await componentPage({ as: "owner" });
	show(page, standIn({ list: () => ({ ok: BOARD }) }));

	assert.deepEqual(await titles(page, "Ideas"), ["Task a", "Task b"]);
	assert.deepEqual(
		page.screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent),
		["Ideas 2", "Next 0", "Doing 1"],
	);
	page.screen.getByText("Has no text");
	page.screen.getByText("The service is paused.");
	const link = page.screen.getByRole("link", { name: "Task c" });
	assert.equal(link.getAttribute("href"), homePath(["c"], BoardApp));
});

it("shows task text as text", async () => {
	const page = await componentPage({ as: "owner" });
	const title = `<img src=x onerror="alert(1)">`;
	const columns = [{ title: "Ideas", drop: null, cards: [card("a", "Idea", { title })] }];
	show(page, standIn({ list: () => ({ ok: { ...BOARD, columns } }) }));

	await page.screen.findByText(title);
	assert.equal(document.querySelector("section img"), null);
});

it("refreshes, but not while hidden", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ list: () => ({ ok: BOARD }) });
	show(page, server, EVERY_MS);
	await waitFor(() => assert.ok(server.askedFor("list").length >= 3));

	setHidden(true);
	await pause(EVERY_MS);
	const before = server.askedFor("list").length;
	await pause(EVERY_MS * 4);
	assert.equal(server.askedFor("list").length, before);

	setHidden(false);
	assert.equal(server.askedFor("list").length, before + 1);
});

it("never refreshes twice at once", async () => {
	const page = await componentPage({ as: "owner" });
	const answer = held<unknown>();
	const server = standIn({ list: () => answer.promise });
	show(page, server, EVERY_MS);
	await page.screen.findByText("Loading tasks…");

	await pause(EVERY_MS * 4);
	assert.equal(server.askedFor("list").length, 1);
	answer.resolve({ ok: BOARD });
	await column(page, "Ideas");
});

it("keeps the tasks when a refresh fails", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ list: () => ({ ok: BOARD }) });
	show(page, server, EVERY_MS);
	await column(page, "Ideas");
	server.answers.list = () => LOST;

	const alert = await page.screen.findByRole("alert");
	assert.match(alert.textContent, /^Notion can't be reached\. Last updated .*\d/);
	assert.deepEqual(await titles(page, "Ideas"), ["Task a", "Task b"]);

	server.answers.list = () => ({ ok: BOARD });
	await waitFor(() => assert.equal(page.screen.queryByRole("alert"), null));
});

it("says how to start when there are no tasks", async () => {
	const page = await componentPage({ as: "owner" });
	const columns = [{ title: "Ideas", drop: null, cards: [] }];
	show(page, standIn({ list: () => ({ ok: { ...BOARD, columns } }) }));

	await page.screen.findByText("No tasks yet. Add one in Notion.");
});

it("drops a card into a column that takes it", async () => {
	const page = await componentPage({ as: "owner" });
	const answer = held<unknown>();
	const server = standIn({ list: () => ({ ok: BOARD }), move: () => answer.promise });
	show(page, server);
	await drag(page, "Task a", "Next");

	// At once, before the server answers
	await waitFor(async () => assert.deepEqual(await titles(page, "Next"), ["Task a"]));
	assert.deepEqual(await titles(page, "Ideas"), ["Task b"]);
	assert.deepEqual(server.askedFor("move"), [{ id: "a", from: "Idea", to: "Soon" }]);

	const [ideas, next, doing] = BOARD.columns;
	const moved = [{ ...ideas!, cards: [] }, { ...next!, cards: [card("a", "Soon")] }, doing!];
	server.answers.list = () => ({ ok: { ...BOARD, columns: moved } });
	answer.resolve({ ok: {} });
	await waitFor(async () => assert.deepEqual(await titles(page, "Ideas"), []));
	assert.deepEqual(await titles(page, "Next"), ["Task a"]);
});

it("puts a card back when the move is refused", async () => {
	const page = await componentPage({ as: "owner" });
	const refusal = { error: "refused", message: "The agent is working on it." };
	show(page, standIn({ list: () => ({ ok: BOARD }), move: () => refusal }));
	await drag(page, "Task a", "Next");

	assert.match((await page.screen.findByRole("alert")).textContent, /The agent is working on it\./);
	assert.deepEqual(await titles(page, "Ideas"), ["Task a", "Task b"]);
	assert.deepEqual(await titles(page, "Next"), []);
});

it("does not accept a card where nothing may drop", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ list: () => ({ ok: BOARD }) });
	show(page, server);
	await drag(page, "Task a", "Doing");
	await drag(page, "Task a", "Ideas");

	await pause(20);
	assert.deepEqual(server.askedFor("move"), []);
});

for (const [who, options, expected] of [
	["the owner", { as: "owner" }, homePath([], BoardApp)],
	["nobody else", {}, undefined],
] as const) {
	it(`shows the tile to ${who}`, async () => {
		const page = await componentPage(options);
		const told: (HomeTile | null)[] = [];
		page.render(<BoardTile onTile={(tile) => told.push(tile)} />);

		await waitFor(() => assert.ok(told.length > 0));
		if (expected !== undefined) await waitFor(() => assert.ok(told.at(-1)));
		await page.loaded();
		assert.equal(told.at(-1)?.path, expected);
	});
}
