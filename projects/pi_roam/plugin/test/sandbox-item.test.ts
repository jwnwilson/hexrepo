// The owner makes the Sandboxes item in a whole Pi Roam, from its own menu.
import assert from "node:assert/strict";
import { it } from "node:test";
import { BACKGROUND_CONTEXT as context } from "@earendil-works/pi-roam/v1";
import { Project } from "@earendil-works/pi-roam/v1/coding";
import { makeWorkspace, Things } from "@earendil-works/pi-roam/v1/server";
import { DESKTOP, openPage, owner } from "@earendil-works/pi-roam/v1/testing";
import { SandboxesKind } from "../contract.ts";
import { installed, piOf } from "./world.ts";

it("the owner can make the item from the project's menu", async () => {
	const page = await openPage({ plugins: [await installed()], as: owner, viewport: DESKTOP }, context);
	const { browser, server } = page;
	try {
		await server.host.root(async (ctx) => {
			const input = { folder: server.home };
			const place = { workspace: await piOf(ctx), name: "Shared", by: { kind: "manual" } as const, input };
			await makeWorkspace(await ctx.get(Things, {}), Project, place, ctx);
		}, context);
		await page.open("/?app=pi.coding.app");

		await browser.click('[aria-label="Actions for Shared"]');
		const isNew =
			"[...document.querySelectorAll('[role=menu] *')].findLast((it) => it.textContent.trim() === 'New…')";
		await browser.wait(isNew);
		await browser.evaluate(`${isNew}.click()`);
		await browser.click(`[data-things-make="${SandboxesKind.name}"]`);

		const empty = "Add the sandboxes as SSH machines in this project.";
		await browser.wait(`document.querySelector("main")?.textContent.includes(${JSON.stringify(empty)})`);
		assert.match(await browser.evaluate<string>("location.pathname"), /\/t\//);
		assert.deepEqual(browser.errors, []);
	} finally {
		await page.close(context);
	}
});
