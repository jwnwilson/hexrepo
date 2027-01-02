// The dictation plugin that the image has, which is somebody else's, in our Pi Roam with a stand-in for Whisper.
import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, it } from "node:test";
import { WhisperKind, WhisperSettings } from "@andornaut/pi-roam-whisper-dictation/contract";
import {
	BACKGROUND_CONTEXT as context,
	idOf,
	type PiRoamPrincipal,
	ThingsList,
	until,
	viewer,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { Project } from "@earendil-works/pi-roam/v1/coding";
import { makeWorkspace, Things } from "@earendil-works/pi-roam/v1/server";
import {
	DESKTOP,
	type OpenedPage,
	openPage,
	owner,
	person,
	refused,
	TEST_MODEL_PROVIDER,
} from "@earendil-works/pi-roam/v1/testing";
import { sessionFor } from "../sessions.ts";
import { type WhisperStandIn, whisperStandIn } from "./whisper-stand-in.ts";
import { chooseModel, dictation, installed, piOf, startWorld, worldOn } from "./world.ts";

const MESSAGE = "[data-message]";
const button = (label: string) => `button[aria-label="${label}"]:not(:disabled)`;
const DICTATE = button("Dictate with Whisper");
const STOP = button("Stop and transcribe");
const RETRY = button("Retry Whisper dictation");
const draft = `(({ value, innerText }) => value ?? innerText)(document.querySelector("${MESSAGE}")).trim()`;
const exists = (selector: string) => `document.querySelector(${JSON.stringify(selector)}) !== null`;
const problem = `document.querySelector('[data-composer] [role="alert"]')?.innerText ?? ""`;
/** A microphone that hums. The browser only starts it after a click, which the button gets. */
const MICROPHONE = `navigator.mediaDevices.getUserMedia = async () => {
	const sound = new AudioContext();
	const hum = sound.createOscillator();
	const out = sound.createMediaStreamDestination();
	hum.connect(out);
	hum.start();
	await sound.resume();
	return out.stream;
};
globalThis.recordedParts = 0;
globalThis.MediaRecorder = class extends MediaRecorder {
	constructor(...args) {
		super(...args);
		this.addEventListener("dataavailable", ({ data }) => { if (data.size > 0) globalThis.recordedParts += 1; });
	}
};`;
/** The first part can be only the start of the file, which the browser can't play. */
const HAS_SOUND = "globalThis.recordedParts >= 3";
const REFUSED = `navigator.mediaDevices.getUserMedia = async () => {
	throw new DOMException("Permission denied", "NotAllowedError");
};`;

let whisper: WhisperStandIn;
let page: OpenedPage | undefined;

beforeEach(async () => {
	whisper = await whisperStandIn("open a pull request");
	process.env.PI_ROAM_WHISPER_URI = `tcp://127.0.0.1:${whisper.port}`;
});
afterEach(async () => {
	await page?.close(context);
	page = undefined;
	await whisper.close();
	delete process.env.PI_ROAM_WHISPER_URI;
});

/** Opens a session as the owner, with "Hello" typed in its message box. */
async function openDraft() {
	const plugins = [TEST_MODEL_PROVIDER, await installed(), await dictation()];
	page = await openPage({ plugins, as: owner, viewport: DESKTOP }, context);
	const folder = await mkdtemp(join(tmpdir(), "dictation-"));
	const world = worldOn(page.server, folder);
	await chooseModel(world, ["Hi"]);
	await world.ask({
		ask: "start",
		conversation: "c1",
		folder: join(folder, "c1"),
		text: "Go",
		title: "Talk",
		project: "Hexrepo",
	});
	await world.ended("c1");
	const session = await world.root((ctx) => sessionFor("c1", ctx));
	await page.open(`/at/w/${session}?app=pi.coding.app`);
	const { browser } = page;
	await browser.wait(exists(DICTATE));
	await browser.type(MESSAGE, "Hello ");
	return browser;
}

/** Records until the recorder has sound, which takes longer on a busy computer. */
async function record(browser: OpenedPage["browser"], start: string): Promise<void> {
	await browser.evaluate(MICROPHONE);
	await browser.click(start);
	await browser.wait(exists(STOP));
	await browser.wait(HAS_SOUND);
	await browser.click(STOP);
}

// First, because the first test also waits for Pi Roam to warm up, and a browser takes longer
it("lets a friend with one project dictate, but not see where the sound goes", async () => {
	const world = await startWorld(undefined, [await dictation()]);
	try {
		const project = await world.root(async (ctx) => {
			const place = { workspace: await piOf(ctx), name: "Friends", by: { kind: "manual" } as const };
			const made = await makeWorkspace(
				await ctx.get(Things, {}),
				Project,
				{ ...place, input: { folder: world.folder } },
				ctx,
			);
			return made.workspace;
		});
		const friend: PiRoamPrincipal = await person(world.server, { name: "Sam", in: [project], role: viewer }, context);
		const as = { principal: friend };

		const begun = await world.server.host.root(
			async (ctx) => {
				const { list } = await ctx.get(ThingsList, { workspace: project, kind: WhisperKind.name, from: "" });
				const { rows } = await until(list, (now) => now.rows.length > 0, ctx);
				const held = await ctx.get(WhisperKind.contract, {
					workspace: project,
					thing: idOf(WhisperKind, rows[0]!)!,
				});
				assert.equal(withTicks(held, "configure"), undefined);
				return withTicks(held, "use")!.begin({ rate: 16_000, width: 2, channels: 1, bytes: 2 }, ctx);
			},
			context,
			as,
		);

		assert.ok(begun.upload);
		await refused(
			world.server.host.root((ctx) => ctx.get(WhisperSettings, {}), context, as),
			"forbidden",
		);
	} finally {
		await world.close();
	}
});

it("puts what was said after what was typed, also once the microphone was refused", async () => {
	const browser = await openDraft();
	await browser.evaluate(REFUSED);
	await browser.click(DICTATE);
	await browser.wait(exists(RETRY));
	assert.match(await browser.evaluate<string>(problem), /Permission denied/);

	await record(browser, RETRY);

	await browser.wait(`${draft} === "Hello open a pull request"`);
	assert.ok(whisper.received() > 0);
	assert.deepEqual(browser.errors, []);
});

it("keeps the draft and says so when Whisper doesn't answer", async () => {
	const browser = await openDraft();
	await whisper.close();

	await record(browser, DICTATE);

	await browser.wait(exists(RETRY));
	// Not a problem with the recording, which comes first
	assert.match(await browser.evaluate<string>(problem), /ECONNREFUSED|failed|refused/i);
	assert.equal(await browser.evaluate(draft), "Hello");
});
