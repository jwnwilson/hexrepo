import assert from "node:assert/strict";
import { it } from "node:test";
import { type ComponentPage, componentPage } from "@earendil-works/pi-roam/v1/testing/component";
import { fireEvent, waitFor } from "@testing-library/dom";
import { BoardScreen } from "../board-app.tsx";
import type { TaskDetail } from "../contract.ts";
import { BOARD, EVERY_MS, held, LOST, message, pause, standIn, TASK } from "./stand-in.ts";

const LONG_MS = 60_000;
const task = (more: Partial<TaskDetail>) => ({ ok: { ...TASK, ...more } });

function show(
	page: ComponentPage,
	{ calls }: ReturnType<typeof standIn>,
	everyMs = LONG_MS,
	task: string | null = "a",
) {
	page.render(<BoardScreen calls={calls} task={task} everyMs={everyMs} />);
}

const box = (page: ComponentPage, name: string) =>
	page.screen.findByRole<HTMLInputElement | HTMLTextAreaElement>("textbox", { name });
const button = (page: ComponentPage, name: string) => page.screen.findByRole<HTMLButtonElement>("button", { name });

it("shows the messages in order, with their links", async () => {
	const page = await componentPage({ as: "owner" });
	const messages = [message("m1", "Agent", "Which footer?"), message("m2", "You", "This one", "https://example.com/")];
	show(page, standIn({ read: () => task({ messages }) }));

	const list = await page.screen.findByRole("region", { name: "Messages" });
	assert.match(list.textContent, /Agent.*Which footer\?.*You.*This one/);
	for (const [name, href] of [
		["This one", "https://example.com/"],
		["Pull request", "https://example.com/pull/1"],
	] as const) {
		const link = page.screen.getByRole("link", { name });
		assert.deepEqual(
			["href", "target", "rel"].map((key) => link.getAttribute(key)),
			[href, "_blank", "noopener noreferrer"],
		);
	}
	assert.equal(page.screen.queryByRole("link", { name: "Session" }), null);
});

it("sends a reply once", async () => {
	const page = await componentPage({ as: "owner" });
	const answer = held<unknown>();
	const server = standIn({ read: () => ({ ok: TASK }), reply: () => answer.promise });
	show(page, server);
	await page.user.type(await box(page, "Reply"), "The page's");
	await page.user.dblClick(await button(page, "Send"));

	assert.deepEqual(server.askedFor("reply"), [{ id: "a", text: "The page's", after: "m1" }]);
	answer.resolve(task({ messages: [...TASK.messages, message("m2", "You", "The page's")] }));
	await waitFor(async () => assert.equal((await box(page, "Reply")).value, ""));
	page.screen.getByText("The page's");
});

it("keeps a reply that failed, and sends it with the same place", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ read: () => ({ ok: TASK }), reply: () => LOST });
	show(page, server, EVERY_MS);
	await page.user.type(await box(page, "Reply"), "This one");
	await page.user.click(await button(page, "Send"));
	await waitFor(() => assert.equal(server.askedFor("reply").length, 1));

	// It did arrive, and a refresh shows it
	server.answers.read = () => task({ messages: [...TASK.messages, message("m2", "You", "It arrived")] });
	await page.screen.findByText("It arrived");
	assert.equal((await box(page, "Reply")).value, "This one");
	await page.user.click(await button(page, "Send"));
	await waitFor(() => assert.equal(server.askedFor("reply").length, 2));
	assert.deepEqual(server.askedFor("reply")[1], { id: "a", text: "This one", after: "m1" });
});

it("refreshing keeps what I typed", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ read: () => ({ ok: TASK }) });
	show(page, server, EVERY_MS);
	for (const name of ["Reply", "Title", "Description"]) await page.user.type(await box(page, name), " mine");

	server.answers.read = () => task({ messages: [message("m2", "Agent", "Done")], status: "Soon", version: "v2" });
	await page.screen.findByText("Done");
	assert.equal((await box(page, "Reply")).value, " mine");
	assert.equal((await box(page, "Title")).value, "Make the footer shorter mine");
	assert.equal((await box(page, "Description")).value, "It is too tall. mine");
	assert.equal((await button(page, "Save")).disabled, false);
});

it("leaving and coming back keeps what I typed", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ list: () => ({ ok: BOARD }), read: (id) => task({ id }) });
	show(page, server);
	await page.user.type(await box(page, "Reply"), "Half a reply");

	show(page, server, LONG_MS, "b");
	await waitFor(async () => assert.equal((await box(page, "Reply")).value, ""));
	show(page, server, LONG_MS, null);
	await page.screen.findByRole("region", { name: "Ideas" });
	show(page, server);
	assert.equal((await box(page, "Reply")).value, "Half a reply");
});

it("saves only the changed fields", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ read: () => ({ ok: TASK }), save: () => task({ title: "New", version: "v2" }) });
	show(page, server);
	const title = await box(page, "Title");
	assert.equal((await button(page, "Save")).disabled, true);
	await page.user.clear(title);
	await page.user.type(title, "New");
	await page.user.click(await button(page, "Save"));

	assert.deepEqual(server.askedFor("save"), [{ id: "a", version: "v1", title: "New" }]);
	await waitFor(async () => assert.equal((await button(page, "Save")).disabled, true));
});

it("saves my words when only the status had moved on", async () => {
	const page = await componentPage({ as: "owner" });
	const moved = { ...TASK, status: "Soon", version: "v2" };
	const server = standIn({
		read: () => ({ ok: TASK }),
		save: ({ version }: { version: string }) =>
			version === "v2" ? { ok: moved } : { error: "changed", message: "It changed.", task: moved },
	});
	show(page, server);
	await page.user.type(await box(page, "Title"), "!");
	await page.user.click(await button(page, "Save"));

	await waitFor(() => assert.equal(server.askedFor("save").length, 2));
	await waitFor(() => assert.equal(page.screen.queryByRole("alert"), null));
});

it("shows both versions when the task changed", async () => {
	const page = await componentPage({ as: "owner" });
	const theirs = { ...TASK, text: "Their words", version: "v2" };
	const server = standIn({
		read: () => ({ ok: TASK }),
		save: ({ version }: { version: string }) =>
			version === "v2" ? { ok: theirs } : { error: "changed", message: "The task changed in Notion.", task: theirs },
	});
	show(page, server);
	await page.user.type(await box(page, "Description"), " Mine");
	await page.user.click(await button(page, "Save"));

	const conflict = await page.screen.findByRole("region", { name: "The new version:" });
	assert.match(conflict.textContent, /Their words/);
	assert.equal(page.screen.getAllByRole("alert").length, 1);
	assert.equal((await box(page, "Description")).value, "It is too tall. Mine");
	assert.equal((await button(page, "Save")).disabled, true);

	await page.user.click(await button(page, "Use mine"));
	await page.user.click(await button(page, "Save"));
	await waitFor(() => assert.equal(server.askedFor("save").length, 2));
	assert.deepEqual(server.askedFor("save")[1], { id: "a", version: "v2", text: "It is too tall. Mine" });
});

it("can use the new version instead of mine", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ read: () => ({ ok: TASK }) });
	show(page, server, EVERY_MS);
	await page.user.type(await box(page, "Description"), " Mine");
	server.answers.read = () => task({ text: "Their words", version: "v2" });

	await page.user.click(await button(page, "Use the new one"));
	await waitFor(async () => assert.equal((await box(page, "Description")).value, "Their words"));
	assert.equal(page.screen.queryByRole("alert"), null);
});

it("offers the statuses it is given, and saves a choice at once", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ read: () => ({ ok: TASK }), save: () => task({ status: "Soon", version: "v2" }) });
	show(page, server);
	const status = await page.screen.findByRole<HTMLSelectElement>("combobox", { name: "Status" });
	assert.deepEqual(
		[...status.options].map((option) => option.value),
		TASK.statuses,
	);
	fireEvent.change(status, { target: { value: "Soon" } });

	assert.deepEqual(server.askedFor("save"), [{ id: "a", version: "v1", status: "Soon" }]);
	await waitFor(() => assert.equal(status.value, "Soon"));
});

it("cannot reply when replying is closed", async () => {
	const page = await componentPage({ as: "owner" });
	show(page, standIn({ read: () => task({ reply: { isOpen: false, hint: "Replies are closed." } }) }));

	assert.equal((await box(page, "Reply")).disabled, true);
	page.screen.getByText("Replies are closed.");
});

it("cannot edit text that Notion only gave part of", async () => {
	const page = await componentPage({ as: "owner" });
	show(page, standIn({ read: () => task({ text: null }) }));

	assert.equal((await box(page, "Description")).readOnly, true);
	page.screen.getByText("Notion only gave part of this text. Edit it in Notion.");
});

it("a deleted task keeps my text", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ read: () => ({ ok: TASK }) });
	show(page, server);
	await page.user.type(await box(page, "Reply"), "My reply");
	server.answers.read = () => ({ error: "gone", message: "This task was deleted." });
	server.answers.reply = server.answers.read;
	await page.user.click(await button(page, "Send"));
	assert.match((await page.screen.findByRole("alert")).textContent, /This task was deleted\./);
	assert.equal((await box(page, "Reply")).value, "My reply");

	show(page, server, LONG_MS, null);
	server.answers.list = () => ({ ok: BOARD });
	show(page, server);
	await page.screen.findByText("My reply");
	page.screen.getByRole("link", { name: "← All tasks" });
});

it("does not let an older refresh undo a change", async () => {
	const page = await componentPage({ as: "owner" });
	const late = held<unknown>();
	const server = standIn({ read: () => ({ ok: TASK }), save: () => task({ status: "Soon", version: "v2" }) });
	show(page, server, EVERY_MS);
	const status = await page.screen.findByRole<HTMLSelectElement>("combobox", { name: "Status" });
	server.answers.read = () => late.promise;
	await pause(EVERY_MS * 2);
	fireEvent.change(status, { target: { value: "Soon" } });
	await waitFor(() => assert.equal(status.value, "Soon"));

	late.resolve({ ok: TASK });
	server.answers.read = () => held<unknown>().promise;
	await pause(20);
	assert.equal(status.value, "Soon");
});

it("sends the same words again as a new reply once I retype them", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ read: () => ({ ok: TASK }), reply: () => LOST });
	show(page, server, EVERY_MS);
	await page.user.type(await box(page, "Reply"), "Yes");
	await page.user.click(await button(page, "Send"));
	await waitFor(() => assert.equal(server.askedFor("reply").length, 1));

	// It did arrive, and the agent asked something else
	server.answers.read = () => task({ messages: [...TASK.messages, message("m3", "Agent", "And this?")] });
	await page.screen.findByText("And this?");
	await page.user.clear(await box(page, "Reply"));
	await page.user.type(await box(page, "Reply"), "Yes");
	await page.user.click(await button(page, "Send"));
	await waitFor(() => assert.equal(server.askedFor("reply").length, 2));
	assert.deepEqual(server.askedFor("reply")[1], { id: "a", text: "Yes", after: "m3" });
});

it("still knows what it is sending after I leave and come back", async () => {
	const page = await componentPage({ as: "owner" });
	const answer = held<unknown>();
	const server = standIn({ list: () => ({ ok: BOARD }), read: () => ({ ok: TASK }), reply: () => answer.promise });
	show(page, server);
	await page.user.type(await box(page, "Reply"), "One");
	await page.user.click(await button(page, "Send"));
	show(page, server, LONG_MS, null);
	await page.screen.findByRole("region", { name: "Ideas" });
	show(page, server);

	assert.equal((await button(page, "Send")).disabled, true);
	assert.equal((await box(page, "Reply")).readOnly, true);
	server.answers.read = () => task({ messages: [...TASK.messages, message("m2", "You", "It arrived")] });
	answer.resolve(server.answers.read(undefined as never));
	await page.screen.findByText("It arrived");
	assert.equal((await box(page, "Reply")).value, "");
	assert.equal(server.askedFor("reply").length, 1);
});

it("does not call my own half-saved words someone else's", async () => {
	const page = await componentPage({ as: "owner" });
	const server = standIn({ read: () => ({ ok: TASK }), save: () => LOST });
	show(page, server, EVERY_MS);
	await page.user.type(await box(page, "Title"), "!");
	await page.user.type(await box(page, "Description"), " Mine");
	await page.user.click(await button(page, "Save"));
	await page.screen.findByRole("alert");

	// Notion took the description, but not the title
	server.answers.read = () => task({ text: "It is too tall. Mine", version: "v2", status: "Soon" });
	const status = await page.screen.findByRole<HTMLSelectElement>("combobox", { name: "Status" });
	await waitFor(() => assert.equal(status.value, "Soon"));
	assert.equal(page.screen.queryByRole("region", { name: "The new version:" }), null);
	assert.equal((await button(page, "Save")).disabled, false);
});
