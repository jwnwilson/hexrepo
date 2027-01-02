// The board in a whole Pi Roam, opened as its owner does, with a program that answers for the task rules.
import assert from "node:assert/strict";
import { chmod, mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { it } from "node:test";
import { BACKGROUND_CONTEXT as context, type KindName, until } from "@earendil-works/pi-roam/v1";
import { ThisDevice } from "@earendil-works/pi-roam/v1/environments";
import { OneThing } from "@earendil-works/pi-roam/v1/server";
import { DESKTOP, openPage, owner, thingsStore } from "@earendil-works/pi-roam/v1/testing";
import { tasksPlugin } from "../plugin.ts";
import { LIST, TASK } from "./stand-in.ts";
import { automations, boardIn, eventually, installed, rcarmo, worldOn } from "./world.ts";

const ENTRY = '[data-plugins] [data-plugin="board"] a[href*="/t/"]';
const USAGE = '[data-plugins] [data-plugin="usage"] a[href*="/t/"]';
const GOALS = '[data-plugins] [data-plugin="goals"] a';
const IMAGES = '[data-plugins] [data-plugin="images"] a[href*="/t/"]';
const AUTOMATIONS = "[data-automations-rail]";
const WHITEBOARDS = '[data-coding-rail] button[title="Whiteboards"]';
/** The project that holds the session. */
const PROJECT = '[data-coding-item-of="place"]';

/** Pi Roam finds `notion-tasks` by its name, as in the image. */
async function answerWithStandIn(): Promise<void> {
	const folder = await mkdtemp(join(tmpdir(), "notion-tasks-"));
	const program = join(folder, "notion-tasks");
	await writeFile(
		program,
		`#!${process.execPath}
const list = ${JSON.stringify(LIST)}, task = ${JSON.stringify(TASK)};
require("node:readline").createInterface({ input: process.stdin }).once("line", (line) => {
	console.log(JSON.stringify({ ok: JSON.parse(line).do === "list" ? list : task }));
	process.exit();
});
`,
	);
	await chmod(program, 0o755);
	process.env.PATH = `${folder}${delimiter}${process.env.PATH}`;
}

it("opens the board from the coding sidebar, and a task from the board", async () => {
	await answerWithStandIn();
	const page = await openPage({ plugins: [await installed()], as: owner, viewport: DESKTOP }, context);
	const { browser } = page;
	try {
		await page.open("/?app=pi.coding.app");
		await browser.click(ENTRY);
		await browser.wait(`document.querySelector(".task-board a[href*='/-/a']")`);
		assert.ok(await browser.evaluate(`document.querySelector('${ENTRY}') !== null`), "the sidebar is still there");

		await browser.click(".task-board a[href*='/-/a']");
		await browser.wait(`document.querySelector(".task-board dialog")`);
		assert.match(await browser.evaluate<string>("location.pathname"), /\/-\/a$/);

		await browser.back();
		await browser.wait(`document.querySelector(".task-board") && !document.querySelector(".task-board dialog")`);
		assert.deepEqual(browser.errors, []);
	} finally {
		await page.close(context);
	}
});

it("lists the plugins together above the projects, with icons of one size and a line below", async () => {
	await answerWithStandIn();
	const plugins = [await installed(), await automations(), join(import.meta.dirname, "whiteboard"), await rcarmo()];
	const page = await openPage({ plugins, as: owner, viewport: DESKTOP }, context);
	const { browser } = page;
	/** The top of each one on the screen, so that a hidden one doesn't count. */
	const tops = (selector: string) =>
		browser.evaluate<number[]>(
			`[...document.querySelectorAll('${selector}')].filter((it) => it.checkVisibility()).map((it) => it.getBoundingClientRect().top)`,
		);
	/** How large each plugin's icon looks: its longer side, without the empty space around it. Not the ⋯ of a row. */
	const iconSizes = () =>
		browser.evaluate<number[]>(
			`[...document.querySelectorAll('[data-plugins] svg path')].filter((it) => !it.closest("[data-icon-button]")).map((it) => it.getBoundingClientRect()).map(({ width, height }) => Math.max(width, height))`,
		);
	try {
		const folder = await mkdtemp(join(tmpdir(), "agent-tasks-"));
		const words = { text: "Hello", title: "Footer", project: "Hexrepo" };
		await worldOn(page.server, folder).ask({
			ask: "start",
			conversation: "c1",
			folder: join(folder, "c1"),
			...words,
		});
		await page.open("/?app=pi.coding.app");
		await browser.wait(`document.querySelector('${AUTOMATIONS}') && document.querySelector('${PROJECT}')`);
		await eventually(async () => {
			const found = [
				await tops(ENTRY),
				await tops(AUTOMATIONS),
				await tops(WHITEBOARDS),
				await tops(USAGE),
				await tops(GOALS),
				await tops(IMAGES),
				await tops("[data-plugins-end]"),
				await tops(PROJECT),
			];
			assert.deepEqual(
				found.map((each) => each.length),
				[1, 1, 1, 1, 1, 1, 1, 1],
			);
			const inOrder = found.flat();
			assert.deepEqual(
				inOrder,
				[...inOrder].sort((a, b) => a - b),
			);
		});
		const sizes = await iconSizes();
		assert.equal(sizes.length, 6);
		// As large as Pi Roam's own icons for the other plugins, give or take a rounding
		assert.ok(Math.min(...sizes) > 13.5 && Math.max(...sizes) < 16.5, `icons of ${sizes.join(", ")} px`);
		assert.deepEqual(browser.errors, []);
	} finally {
		await page.close(context);
	}
});

it("opens the usage of all sessions from the coding sidebar, without a session", async () => {
	const page = await openPage({ plugins: [await installed(), await rcarmo()], as: owner, viewport: DESKTOP }, context);
	const { browser } = page;
	try {
		await page.open("/?app=pi.coding.app");
		await browser.click(USAGE);
		await browser.wait(`document.querySelector('[data-usage-pane="ready"] [data-usage-report]')?.checkVisibility()`);
		assert.ok(
			await browser.evaluate(`document.querySelector('${USAGE}')?.checkVisibility()`),
			"the sidebar is there",
		);
		assert.deepEqual(browser.errors, []);
	} finally {
		await page.close(context);
	}
});

it("opens Goals beside a session, from the list of sessions and then from the session itself", async () => {
	const page = await openPage({ plugins: [await installed(), await rcarmo()], as: owner, viewport: DESKTOP }, context);
	const { browser } = page;
	const pane = `document.querySelector('[data-goals-pane]')?.checkVisibility()`;
	try {
		const folder = await mkdtemp(join(tmpdir(), "agent-tasks-"));
		const words = { text: "Hello", title: "Footer", project: "Hexrepo" };
		const world = worldOn(page.server, folder);
		await world.ask({ ask: "start", conversation: "c1", folder: join(folder, "c1"), ...words });
		await page.open("/?app=pi.coding.app");
		await browser.click(GOALS);
		await browser.click("[data-goal-sessions] a");
		await browser.wait(pane);

		// Back in the session without the pane, the entry skips the list
		const session = await browser.evaluate<string>(`location.pathname.split("/-/")[0]`);
		await page.open(`${session}?app=pi.coding.app`);
		await browser.wait(`document.querySelector('${GOALS}')?.href.includes("~side")`);
		await browser.click(GOALS);
		await browser.wait(pane);
		assert.ok((await browser.evaluate<string>("location.pathname")).startsWith(session));
		assert.deepEqual(browser.errors, []);
	} finally {
		await page.close(context);
	}
});

it("shows what to ask for from the Images entry", async () => {
	const page = await openPage({ plugins: [await installed(), await rcarmo()], as: owner, viewport: DESKTOP }, context);
	const { browser } = page;
	try {
		await page.open("/?app=pi.coding.app");
		await browser.click(IMAGES);
		await browser.wait(`document.querySelectorAll("[data-image-examples] button").length > 3`);
		assert.deepEqual(browser.errors, []);
	} finally {
		await page.close(context);
	}
});

it("still lists the board where a project has it disabled, to enable it again", async () => {
	const page = await openPage({ plugins: [await installed()], as: owner, viewport: DESKTOP }, context);
	const { browser, server } = page;
	try {
		const { host } = server;
		const things = await thingsStore(host, context);
		const machine = await host.root(async (ctx) => {
			const { thing } = await ctx.get(OneThing, { kind: ThisDevice.name });
			return until(thing, (id) => id !== "", ctx);
		}, context);
		const input = { machine, folder: await mkdtemp(join(tmpdir(), "shop-")) };
		const by = { kind: "plugin", plugin: tasksPlugin.name } as const;
		const kind = "pi.coding.project" as KindName;
		const shop = await things.makeWorkspace({ kind, workspace: things.pi, name: "Shop", input, by }, context);
		const board = await host.root(boardIn, context);
		await things.setSwitch({ workspace: shop, item: { kind: "thing", thing: board }, shown: false }, context);

		await page.open(`/w/${things.pi}/${shop}?app=pi.coding.app`);
		await browser.click("[data-coding-things-switch]");
		await browser.click(`[data-coding-level="${shop}"] [data-coding-things-fold="hidden"]`);
		await browser.wait(`document.querySelector('[data-coding-folded="hidden"]')?.checkVisibility()`);
	} finally {
		await page.close(context);
	}
});
