// The board's page, which OpenHands shows too: projects/openhands/apps/task-board/src/page.js. `npm run page` copies it
// here as board-page.js, and so does the image.

/** Resolves to what the task rules answer, or to a problem. It never throws. */
export type Ask = (request: { readonly do: string }) => Promise<unknown>;

/** The address of a task, or of the board for null. */
export type Address = (task: string | null) => string;

/** What was typed, and the last list. Only the page looks inside. */
export type Memory = { readonly tasks: Map<string, unknown> };
export function newMemory(): Memory;

export type Page = {
	readonly container: HTMLElement;
	/** The open task's ID, or null for only the board. */
	readonly task: string | null;
	readonly memory: Memory;
	readonly ask: Ask;
	readonly address: Address;
	navigate(address: string): void;
};
/** Shows the page, and returns how to close it. */
export function openPage(page: Page): () => void;

export const STYLES: string;
