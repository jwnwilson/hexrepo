// The prompt section that asks the agent for suggested replies (see `suggestions-text.ts`). Its text is fixed, so it never
// adds a system entry after the first request, and it costs no prompt cache.
import { defineExtension, section } from "@earendil-works/pi-roam/v1/worker";
import { tasksPlugin } from "./plugin.ts";
import { SUGGESTIONS_TEXT } from "./suggestions-text.ts";

export const SUGGESTIONS = defineExtension({
	name: tasksPlugin.id("suggestions"),
	sections: [section("suggestions", () => SUGGESTIONS_TEXT)],
});
