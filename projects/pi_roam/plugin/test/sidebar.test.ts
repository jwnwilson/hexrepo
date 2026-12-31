// The board in a whole Pi Roam, opened as its owner does, with a program that answers for the task rules.
import assert from "node:assert/strict";
import { chmod, mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { it } from "node:test";
import { BACKGROUND_CONTEXT as context } from "@earendil-works/pi-roam/v1";
import { DESKTOP, openPage, owner } from "@earendil-works/pi-roam/v1/testing";
import { LIST, TASK } from "./stand-in.ts";
import { installed } from "./world.ts";

const ENTRY = '[data-coding-rail] a[href*="/t/"]';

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
