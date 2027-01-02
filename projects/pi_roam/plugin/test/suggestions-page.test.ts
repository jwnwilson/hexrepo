// Suggested replies under a session's composer, in a whole Pi Roam, in a browser: the boxes of a finished reply, and a box sends it.
import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { it } from "node:test";
import { BACKGROUND_CONTEXT as context } from "@earendil-works/pi-roam/v1";
import { DESKTOP, openPage, owner, TEST_MODEL_PROVIDER } from "@earendil-works/pi-roam/v1/testing";
import { sessionFor } from "../sessions.ts";
import { chooseModel, installed, worldOn } from "./world.ts";

const BOX = "[data-suggestion]";
const ASKED = `document.body.innerText.includes(${JSON.stringify("Open a pull request")})`;
const SUGGEST = `<!-- suggestions: ["Open a pull request", "Explain the test"] -->`;

it("offers the suggestions of a finished reply as boxes, and a box sends its text", async () => {
	const page = await openPage(
		{ plugins: [TEST_MODEL_PROVIDER, await installed()], as: owner, viewport: DESKTOP },
		context,
	);
	const folder = await mkdtemp(join(tmpdir(), "agent-tasks-"));
	const world = worldOn(page.server, folder);
	await chooseModel(world, [`The tests pass.\n${SUGGEST}`, "Opened the pull request."]);
	await world.ask({
		ask: "start",
		conversation: "c1",
		folder: join(folder, "c1"),
		text: "Run the tests",
		title: "Footer",
		project: "Hexrepo",
	});
	await world.ended("c1");
	const session = (await world.root((ctx) => sessionFor("c1", ctx)))!;
	try {
		await page.open(`/at/w/${session}?app=pi.coding.app`);
		await page.browser.wait(`document.querySelectorAll("${BOX}").length === 2`);
		assert.deepEqual(
			await page.browser.evaluate(`[...document.querySelectorAll("${BOX}")].map((box) => box.textContent)`),
			["Open a pull request", "Explain the test"],
		);
		// The hidden line stays hidden
		assert.equal(await page.browser.evaluate(`document.body.innerText.includes("suggestions:")`), false);

		await page.browser.click(BOX);
		await page.browser.wait(ASKED);
		await page.browser.wait(`document.body.innerText.includes("Opened the pull request.")`);
		// The new reply has no suggestions, so no boxes are left
		await page.browser.wait(`document.querySelectorAll("${BOX}").length === 0`);
		assert.deepEqual(page.browser.errors, []);
	} finally {
		await page.close(context);
	}
});
