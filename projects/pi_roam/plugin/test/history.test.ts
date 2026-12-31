// What the model is sent in a fork, on two real session workers with a stand-in for the model.
import assert from "node:assert/strict";
import { after, before, it } from "node:test";
import { BACKGROUND_CONTEXT as context } from "@earendil-works/pi-roam/v1";
import { conversationId } from "@earendil-works/pi-roam/v1/harness";
import { ROOT_MAIN } from "@earendil-works/pi-roam/v1/sessions";
import {
	TEST_MODEL_PROVIDER,
	type TestHarness,
	type TestServer,
	testHarness,
	testServer,
} from "@earendil-works/pi-roam/v1/testing";
import {
	type Conversation,
	type EntryId,
	fauxAssistantMessage,
	fauxText,
	fauxToolCall,
	type Message,
} from "@earendil-works/pi-roam/v1/worker";
import { findAnswer, type Pair, readPage, writeNote, writePage } from "../history.ts";

const PICTURE = { type: "image", data: "iVBORw0KGgo=", mimeType: "image/png" } as const;

let server: TestServer;
let original: TestHarness;
let fork: TestHarness;
let other: TestHarness;
before(async () => {
	server = await testServer({ plugins: [TEST_MODEL_PROVIDER] }, context);
	const start = () => testHarness(server, { plugins: [] }, context);
	[original, fork, other] = await Promise.all([start(), start(), start()]);
});
after(async () => {
	await Promise.allSettled([original, fork, other].map((session) => session?.close(context)));
	await server?.close(context);
});

async function mainOf(session: TestHarness): Promise<Conversation> {
	const { durable } = await session.harness(context);
	return (await durable.conversation(conversationId(ROOT_MAIN), context))!;
}

/** What the model is sent for this question, without the lines that say where the session is. */
async function sent(session: TestHarness, question: string): Promise<string[]> {
	let messages: readonly Message[] = [];
	session.respond([
		(request) => {
			messages = request.messages;
			return fauxAssistantMessage([fauxText(`Answer to ${question}`)]);
		},
	]);
	assert.equal((await session.ask(question, context)).status, "done");
	return messages
		.filter((message) => message.role !== "system")
		.map((message) => JSON.stringify(message, (key, value) => (key === "timestamp" ? undefined : value)));
}

async function copyInto(target: Conversation, upTo: EntryId): Promise<readonly Pair[]> {
	const from = await mainOf(original);
	let copied: readonly Pair[] = [];
	for (let isLast = false; !isLast; ) {
		const page = await readPage(from, copied.at(-1)?.from ?? null, upTo, context);
		// As it travels between the two workers
		const entries = JSON.parse(JSON.stringify(page.entries));
		copied = [...copied, ...(await writePage(target, copied, entries, context))];
		isLast = page.isLast;
	}
	return copied;
}

it("gives a fork the history up to an answer, with its hidden reasoning, tool results and pictures", async () => {
	const from = await mainOf(original);
	assert.equal(await findAnswer(from, null, context), null);
	const reasoning = { type: "thinking", thinking: "Hidden", thinkingSignature: "SIGNED" } as const;
	const call = fauxToolCall("codemode", { code: "return 'PEAR'" });
	original.respond([
		fauxAssistantMessage([reasoning, fauxText("Looking"), call], { stopReason: "toolUse", timestamp: 1000 }),
		fauxAssistantMessage([fauxText("Noted.")], { timestamp: 2000 }),
	]);
	await original.ask("Remember APPLE", context);
	const user: Message = { role: "user", content: [PICTURE], timestamp: 1 };
	await from.commit((tx) => tx.appendEntry(from.id, { kind: "test.picture", model: [user] }), context);
	await sent(original, "And FIG");
	const upTo = (await findAnswer(from, null, context))!;

	await copyInto(await mainOf(fork), upTo);
	await fork.restart(context);

	const wanted = await sent(original, "Which words?");
	assert.deepEqual(await sent(fork, "Which words?"), wanted);
	for (const word of ["APPLE", "SIGNED", "PEAR", PICTURE.data, "FIG"]) assert.match(wanted.join(), new RegExp(word));
	assert.doesNotMatch((await sent(original, "Only here")).join(), /Only there/);
	assert.doesNotMatch((await sent(fork, "Only there")).join(), /Only here/);
});

it("copies a compacted history, but not a summary made after the answer", async () => {
	const from = await mainOf(original);
	const { items } = await from.entries({ order: "ascending" }, 100, undefined, context);
	const earlier = (await findAnswer(from, null, context))!;
	const kept = items.findLast(({ kind }) => kind === "pi.harness.input")!.id;
	const summary: Message = { role: "user", content: "SUMMARY", timestamp: 1 };
	const edits = [{ target: earlier, action: "omit" as const }];
	await from.commit(
		(tx) => tx.appendEntry(from.id, { kind: "pi.compaction", model: [summary], head: kept, edits }),
		context,
	);
	const wanted = await sent(original, "After the summary");
	assert.match(wanted.join(), /SUMMARY/);
	assert.doesNotMatch(wanted.join(), /APPLE/);

	const target = await mainOf(other);
	const copied = await copyInto(target, (await findAnswer(from, null, context))!);
	assert.deepEqual(await sent(other, "Next"), await sent(original, "Next"));

	const { items: early } = await readPage(from, null, earlier, context).then(({ entries }) => ({ items: entries }));
	assert.ok(early.length > 0 && early.every(({ id }) => id <= earlier));
	// In use by now, so nothing may be put in its middle
	await assert.rejects(writePage(target, copied, early, context), /was used/);
});

it("finds an answer by its time, and nothing else", async () => {
	const from = await mainOf(original);
	const { items } = await from.entries({ order: "ascending" }, 100, undefined, context);
	const [looking, noted] = items.filter(({ kind }) => kind === "pi.assistant");
	assert.ok(looking && noted);
	assert.equal(await findAnswer(from, 2000, context), noted.id);
	assert.equal(await findAnswer(from, 1000, context), null, "it called a tool");
	assert.equal(await findAnswer(from, 3000, context), null);
});

it("tells the agent of a fork that it shares its files", async () => {
	await writeNote(await mainOf(fork), original.session, context);
	assert.match((await sent(fork, "Where are you?")).join(), /worktree/);
});
