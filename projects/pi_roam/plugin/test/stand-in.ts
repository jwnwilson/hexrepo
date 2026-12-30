// Answers for the page, with made-up tasks. OpenHands' tests of the page check what it does with them
// (projects/openhands/apps/task-board/test).
import type { Ask } from "../board-page.js";

const CARD = { id: "a", title: "Shorten the footer", status: "Blocked", note: "Question", tags: [], canArchive: true };
export const LIST = {
	isOn: true,
	notice: "",
	view: { name: "For Pi", url: null },
	columns: [
		{ title: "Backlog", drop: "Backlog", cards: [] },
		{ title: "Needs you", drop: null, cards: [CARD] },
	],
};
export const TASK = {
	...CARD,
	statuses: ["Blocked", "Done"],
	text: "It is too tall.",
	version: "v1",
	pullRequest: null,
	conversation: null,
	attributes: [],
	isArchived: false,
	archiveHint: "",
	messages: [],
	reply: { isOpen: true, hint: "The agent will answer." },
};

/** Records what the page asks. */
export function standIn() {
	const asked: { readonly do: string }[] = [];
	const ask: Ask = async (request) => {
		asked.push(request);
		return { ok: request.do === "list" ? LIST : TASK };
	};
	return { asked, ask };
}
