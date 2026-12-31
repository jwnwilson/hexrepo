// Fork, pressed in a whole Pi Roam by its owner.
import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { it } from "node:test";
import { BACKGROUND_CONTEXT as context } from "@earendil-works/pi-roam/v1";
import { DESKTOP, openPage, owner, TEST_MODEL_PROVIDER } from "@earendil-works/pi-roam/v1/testing";
import { sessionFor } from "../sessions.ts";
import { chooseModel, installed, worldOn } from "./world.ts";

const FORK = "[data-transcript-answer-foot] [data-fork]";
const shows = (text: string) => `document.body.innerText.includes(${JSON.stringify(text)})`;

it("opens a fork from the button under an answer, with a line that leads back", async () => {
	const page = await openPage(
		{ plugins: [TEST_MODEL_PROVIDER, await installed()], as: owner, viewport: DESKTOP },
		context,
	);
	const { browser, server } = page;
	const folder = await mkdtemp(join(tmpdir(), "agent-tasks-"));
	const world = worldOn(server, folder);
	try {
		await chooseModel(world, ["The first answer", "The second answer"]);
		const words = { text: "Remember APPLE", title: "Footer", project: "Hexrepo" };
		await world.ask({ ask: "start", conversation: "c1", folder: join(folder, "c1"), ...words });
		await world.ended("c1");
		await world.ask({ ask: "send", conversation: "c1", text: "Remember PEAR" });
		await world.ended("c1");
		const session = await world.root((ctx) => sessionFor("c1", ctx));

		await page.open(`/at/w/${session}?app=pi.coding.app`);
		await browser.wait(`document.querySelectorAll("${FORK}").length === 2`);
		await browser.click(FORK);
		await browser.wait(`!location.pathname.includes("${session}") && document.querySelector("[data-fork-line]")`);
		assert.ok(await browser.evaluate(shows("The first answer")));
		assert.equal(await browser.evaluate(shows("The second answer")), false);
		if (process.env.FORK_SHOT) await browser.screenshot(process.env.FORK_SHOT);

		await browser.click("[data-fork-line] a");
		await browser.wait(shows("The second answer"));
		assert.deepEqual(browser.errors, []);
	} finally {
		await page.close(context);
	}
});
