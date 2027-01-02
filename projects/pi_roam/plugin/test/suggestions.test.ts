// The suggested replies' line, as the agent writes it. The same rules as OpenHands' (`apps/chat-extras`), so a reply works in both.
import assert from "node:assert/strict";
import { it } from "node:test";
import { MAX_LENGTH, MAX_SUGGESTIONS, parseSuggestions } from "../suggestions-text.ts";

const line = (list: unknown) => `Done.\n<!-- suggestions: ${JSON.stringify(list)} -->`;

it("reads one to three suggestions, trimmed, from the line at the end", () => {
	assert.deepEqual(parseSuggestions(line([" Open a PR ", "Stop"])), ["Open a PR", "Stop"]);
	assert.deepEqual(parseSuggestions(`${line(["a"])}\n \n`), ["a"]);
	assert.deepEqual(parseSuggestions(line(["x".repeat(MAX_LENGTH)])), ["x".repeat(MAX_LENGTH)]);
	assert.deepEqual(parseSuggestions(line(["a", "b", "c"].slice(0, MAX_SUGGESTIONS))), ["a", "b", "c"]);
});

it("ignores a line that is missing, wrong, or not at the very end", () => {
	const lists = [[], ["a", "b", "c", "d"], [""], [" "], ["x".repeat(MAX_LENGTH + 1)], [1], { a: 1 }];
	for (const list of lists) assert.deepEqual(parseSuggestions(line(list)), [], JSON.stringify(list));
	const texts = ["", "Done.", "<!-- suggestions: [oops] -->", '<!-- suggestions: ["a"'];
	for (const text of texts) assert.deepEqual(parseSuggestions(text), [], text);
	assert.deepEqual(parseSuggestions(`${line(["a"])}\nMore text`), []);
	assert.deepEqual(parseSuggestions(`${line(["old"])}\n${line(["new"])}`), ["new"]);
});
