// Fork in a whole Pi Roam, in a browser.
import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { it } from "node:test";
import { BACKGROUND_CONTEXT as context, type SessionId } from "@earendil-works/pi-roam/v1";
import {
	DESKTOP,
	type OpenedPage,
	openPage,
	owner,
	person,
	TEST_MODEL_PROVIDER,
} from "@earendil-works/pi-roam/v1/testing";
import { sessionFor } from "../sessions.ts";
import { chooseModel, installed, piOf, worldOn } from "./world.ts";

const FOOT = "[data-transcript-answer-foot]";
const FORK = `${FOOT} [data-fork]`;
const shows = (text: string) => `document.body.innerText.includes(${JSON.stringify(text)})`;

/** Opens a session with two answers, signed in as this person. */
async function openTalk(as: typeof owner): Promise<{ page: OpenedPage; session: SessionId }> {
	const page = await openPage({ plugins: [TEST_MODEL_PROVIDER, await installed()], as, viewport: DESKTOP }, context);
	const folder = await mkdtemp(join(tmpdir(), "agent-tasks-"));
	const world = worldOn(page.server, folder);
	await chooseModel(world, ["The first answer", "The second answer"]);
	const words = { text: "Remember APPLE", title: "Footer", project: "Hexrepo" };
	await world.ask({ ask: "start", conversation: "c1", folder: join(folder, "c1"), ...words });
	await world.ended("c1");
	await world.ask({ ask: "send", conversation: "c1", text: "Remember PEAR" });
	await world.ended("c1");
	const session = (await world.root((ctx) => sessionFor("c1", ctx)))!;
	await page.open(`/at/w/${session}?app=pi.coding.app`);
	await page.browser.wait(`document.querySelectorAll("${FOOT}").length === 2`);
	return { page, session };
}

it("offers no fork to someone who may only read", async () => {
	const reader: typeof owner = async (server, ctx) => {
		const pi = await server.host.root(piOf, ctx);
		return person(server, { name: "Ann", in: [pi], role: "viewer" }, ctx);
	};
	const { page } = await openTalk(reader);
	try {
		await page.browser.settled(FOOT);
		assert.equal(await page.browser.evaluate(`document.querySelectorAll("[data-fork]").length`), 0);
		assert.deepEqual(page.browser.errors, []);
	} finally {
		await page.close(context);
	}
});

it("opens a fork from the button under an answer, with a line that leads back", async () => {
	const { page, session } = await openTalk(owner);
	const { browser } = page;
	try {
		await browser.wait(`document.querySelectorAll("${FORK}").length === 2`);
		await browser.click(FORK);
		await browser.wait(`!location.pathname.includes("${session}") && document.querySelector("[data-fork-line]")`);
		assert.ok(await browser.evaluate(shows("The first answer")));
		assert.equal(await browser.evaluate(shows("The second answer")), false);

		await browser.click("[data-fork-line] a");
		await browser.wait(shows("The second answer"));
		assert.deepEqual(browser.errors, []);
	} finally {
		await page.close(context);
	}
});
