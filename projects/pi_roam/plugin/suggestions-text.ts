// Suggested replies: the agent ends a finished reply with a hidden line that lists what the person might say next, and the
// composer shows each as a box to click. The format and limits are OpenHands' (`apps/chat-extras`, which reads the same line
// from a Claude reply), so an agent writes the same line in both tools. Plain data only: the page and the worker both use it.

/** Most suggestions one reply offers. */
export const MAX_SUGGESTIONS = 3;
/** Longest suggestion, in characters. */
export const MAX_LENGTH = 120;

const LINE = /<!-- suggestions: ((?:(?!-->).)*) -->\s*$/;

/** What the agent is told (English: prompts are never translated). */
export const SUGGESTIONS_TEXT =
	"When there are useful next steps, end your final reply with one hidden line, after everything else: " +
	'<!-- suggestions: ["Open a pull request", "Explain the test"] -->. ' +
	"Use one to three suggestions, written as the person would say them to you, each at most 120 characters. " +
	"Leave the line out when nothing useful comes next. Never mention it, and never put secrets in it.";

/** The suggestions a reply ends with, or none if the line is missing or any part of it is wrong. */
export function parseSuggestions(text: string): readonly string[] {
	const found = LINE.exec(text);
	if (found === null) return [];
	let list: unknown;
	try {
		list = JSON.parse(found[1] ?? "");
	} catch {
		return [];
	}
	if (!Array.isArray(list) || list.length > MAX_SUGGESTIONS) return [];
	if (!list.every((item): item is string => typeof item === "string")) return [];
	const trimmed = list.map((item) => item.trim());
	return trimmed.every((item) => item !== "" && item.length <= MAX_LENGTH) ? trimmed : [];
}
