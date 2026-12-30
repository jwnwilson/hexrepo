// What the owner typed into a task and hasn't saved or sent. It lasts as long as the page.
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

/** Whether someone else changed the words that the owner is editing. */
export function isOutdated({ base }: Draft, task: TaskDetail): boolean {
	return base !== undefined && (base.title !== task.title || base.text !== task.text);
}
