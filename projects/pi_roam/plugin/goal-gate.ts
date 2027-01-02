// Keeps agents from starting or resuming a goal of the Goals plugin. One that gives itself a goal goes on without anybody
// asking, and each turn costs money. So only people start goals, beside the session, and agents may follow and end them.
import { defineExtension, hook, ToolTask } from "@earendil-works/pi-roam/v1/worker";
import { tasksPlugin } from "./plugin.ts";

const GOAL_TOOLS = "rcarmo__goals__";
const CHECKPOINT = `${GOAL_TOOLS}goal__checkpoint`;
/** Any other tool of theirs is refused, also one that a new version adds. */
const HARMLESS: ReadonlySet<string> = new Set(
	["goal__read", "goal__pause", "goal__stop", "pane__open", "pane__close", "settings__read"].map(
		(tool) => `${GOAL_TOOLS}${tool}`,
	),
);

/** Whether the call can set an agent going. A checkpoint can: as `active`, it resumes a paused goal. */
export function startsGoal(name: string, args: Readonly<Record<string, unknown>>): boolean {
	if (name === CHECKPOINT) return args.status === "active";
	return name.startsWith(GOAL_TOOLS) && !HARMLESS.has(name);
}

export const GOAL_GATE = defineExtension({
	name: tasksPlugin.id("goal-gate"),
	hooks: [
		hook(ToolTask, {
			beforeTool: async ({ name, arguments: args }) =>
				startsGoal(name, args)
					? {
							block: "Only people start and resume goals here. Ask for it: they do that in Goals, beside the session. To add a note to a goal that is already running, call checkpoint without a status.",
						}
					: undefined,
		}),
	],
});
