// Answers for the page, with made-up tasks, and a record of what it asked.
import type { Calls } from "../board-app.tsx";
import type { BoardList, Card, Message, Problem, TaskDetail } from "../contract.ts";

export const EVERY_MS = 60;
export const LOST: Problem = { error: "unavailable", message: "Notion can't be reached." };

export const card = (id: string, status: string, more: Partial<Card> = {}): Card => ({
	id,
	title: `Task ${id}`,
	status,
	note: "",
	...more,
});

// Not the real columns, which only the rules know
export const BOARD: BoardList = {
	isOn: false,
	notice: "The service is paused.",
	columns: [
		{ title: "Ideas", drop: "Idea", cards: [card("a", "Idea"), card("b", "Idea", { note: "Has no text" })] },
		{ title: "Next", drop: "Soon", cards: [] },
		{ title: "Doing", drop: null, cards: [card("c", "Doing")] },
	],
};

export const message = (id: string, author: string, text: string, link: string | null = null): Message => ({
	id,
	author,
	writtenAt: "2026-12-30T12:00:00.000Z",
	parts: [{ text, link }],
});

export const TASK: TaskDetail = {
	id: "a",
	title: "Make the footer shorter",
	status: "Idea",
	statuses: ["Idea", "Soon"],
	text: "It is too tall.",
	version: "v1",
	pullRequest: "https://example.com/pull/1",
	conversation: null,
	messages: [message("m1", "Agent", "Which footer?")],
	reply: { isOpen: true, hint: "The agent will answer." },
};

type Asked = { readonly name: keyof Calls; readonly with: unknown };

/** Answers with `answers`, which a test may change as it goes. */
export function standIn(answers: Partial<{ [Name in keyof Calls]: (asked: never) => unknown }>) {
	const asked: Asked[] = [];
	const answer = (name: keyof Calls) => async (request?: unknown) => {
		asked.push({ name, with: request });
		const give = answers[name] as ((request: unknown) => unknown) | undefined;
		if (give === undefined) throw new Error(`The page asked for ${name}`);
		return give(request);
	};
	const names = ["list", "read", "save", "move", "reply"] as const;
	const calls = Object.fromEntries(names.map((name) => [name, answer(name)])) as unknown as Calls;
	const askedFor = (name: keyof Calls) => asked.filter((one) => one.name === name).map((one) => one.with);
	return { calls, answers, askedFor };
}

export function held<T>() {
	return Promise.withResolvers<T>();
}

export const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
