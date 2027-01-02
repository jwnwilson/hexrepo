// The prompt section that asks agents to publish a code review widget for their code changes in hexrepo. Every session's
// agents get it, so it is a fixed text of this plugin: it changes only with a release, never per place.
import { section } from "@earendil-works/pi-roam/v1/worker";
import { tasksPlugin } from "./plugin.ts";

/** The review section's text (English: prompts are never translated). */
export const REVIEW_TEXT =
	"When you change code in hexrepo, publish a code review widget for the diff before asking for review. Generate the " +
	"snapshot with `git diff --no-color origin/main...HEAD`, build it with `projects/pi_roam/widgets/code-review/build.py` " +
	"(read that folder's README first), make the widget with pi__html_widgets__widget__make, and open it with " +
	"pi__things__workspace__open. Post the widget's link in the pull request. Share the widget only with the people who " +
	"should review it.";

/** The `code-review` section: always the same text, so it adds one stable system entry to each conversation. */
export const REVIEW_SECTION = section(tasksPlugin.id("code-review"), () => REVIEW_TEXT);
