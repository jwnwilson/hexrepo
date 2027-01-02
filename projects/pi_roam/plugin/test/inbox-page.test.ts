// A message about a task, in the inbox of a whole Pi Roam, in a browser.
import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { it } from "node:test";
import { BACKGROUND_CONTEXT as context } from "@earendil-works/pi-roam/v1";
import { DESKTOP, openPage, owner } from "@earendil-works/pi-roam/v1/testing";
import { installed, worldOn } from "./world.ts";

const NOTICE = "[data-task-notice]";

it("shows what the agent needs, with safe links only, until it is marked as done", async () => {
	const page = await openPage({ plugins: [await installed()], as: owner, viewport: DESKTOP }, context);
	const { browser } = page;
	try {
		const world = worldOn(page.server, await mkdtemp(join(tmpdir(), "agent-tasks-")));
		const words = { title: "HEX-7 - Fix the footer needs your answer", text: "Should it be blue or green?" };
		const links = { task: "https://www.notion.so/hex-7", pull: "javascript:alert(1)" };
		const told = await world.ask({ ask: "notify", conversation: "", owners: "Ana", ...words, ...links });
		assert.deepEqual(told, { ok: null });

		await page.open("/?app=pi.coding.app");
		await browser.click("[data-coding-inbox-entry]");
		await browser.wait(`document.querySelector("[data-coding-inbox-row]")`);
		await browser.click("[data-coding-inbox-row]");
		await browser.wait(`document.querySelector("${NOTICE} button")`);
		const shown = await browser.evaluate("document.body.innerText");
		for (const part of [...Object.values(words), "For Ana"]) assert.ok(String(shown).includes(part), part);
		const addresses = `[...document.querySelectorAll("${NOTICE} a")].map((link) => link.href)`;
		assert.deepEqual(await browser.evaluate(addresses), [links.task]);

		await browser.click(`${NOTICE} button`);
		await browser.wait(`!document.querySelector("${NOTICE} button")`);
		assert.deepEqual(browser.errors, []);
	} finally {
		await page.close(context);
	}
});
