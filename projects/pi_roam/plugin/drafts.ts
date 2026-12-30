// What the owner typed into a task and hasn't saved or sent, and what is on its way. It lasts as long as the page, so
// leaving a task and coming back changes nothing.
import type { TaskDetail } from "./contract.ts";
import { tasksWeb } from "./web-plugin.ts";

export type Draft = {
	readonly title?: string;
	readonly text?: string;
	/** The title and text the owner started from. */
	readonly base?: { readonly title: string; readonly text: string | null };
	readonly reply?: string;
	/** The last message there was when this reply was first sent. */
	readonly after?: string | null;
};

const EMPTY: Draft = {};
export const Drafts = tasksWeb.pageSlot<Draft>("drafts", { initial: EMPTY });

/** A change that is being sent, or why the last one was refused. */
export type Sending = { readonly isBusy: boolean; readonly refusal: string };
const IDLE: Sending = { isBusy: false, refusal: "" };
export const Sendings = tasksWeb.pageSlot<Sending>("sendings", { initial: IDLE });

export function withoutEdit({ reply, after }: Draft): Draft {
	return { ...(reply !== undefined && { reply }), ...(after !== undefined && { after }) };
}

export function withoutReply({ title, text, base }: Draft): Draft {
	return { ...(title !== undefined && { title }), ...(text !== undefined && { text }), ...(base && { base }) };
}

/** Only what differs from the task, or nothing. */
export function changesOf(draft: Draft, task: TaskDetail): { title?: string; text?: string } | null {
	const title = draft.title?.trim();
	const text = draft.text?.trim();
	const changes = {
		...(title !== undefined && title !== task.title && { title }),
		...(text !== undefined && text !== task.text && { text }),
	};
	return Object.keys(changes).length === 0 ? null : changes;
}

/** Whether the owner typed their way back to the task's own words. */
export function isUntouched({ title, text }: Draft, task: TaskDetail): boolean {
	return (title ?? task.title) === task.title && (text ?? task.text) === task.text;
}

/** Whether someone else changed the words that the owner is editing. Not if they are now the owner's own. */
export function isOutdated({ base, title, text }: Draft, task: TaskDetail): boolean {
	if (base === undefined) return false;
	const isNew = (now: string | null, before: string | null, mine = before) => now !== before && now !== mine?.trim();
	return isNew(task.title, base.title, title) || isNew(task.text, base.text, text);
}
