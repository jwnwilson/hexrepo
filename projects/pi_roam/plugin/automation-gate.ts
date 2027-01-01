// Keeps agents away from the webhooks plugin's automations. One could run on the server without the owner asking, answer
// calls from outside, or wake a Notion task that waits for the owner. So only people make, change and run them, on the
// plugin's page. Agents still have the schedules of the other Automations plugin.
import { agentTool, type KindName } from "@earendil-works/pi-roam/v1";
import { defineExtension, hook, ToolTask } from "@earendil-works/pi-roam/v1/worker";
import { tasksPlugin } from "./plugin.ts";

const AUTOMATION_TOOLS = agentTool("superdao.automations.automation" as KindName, "");

/** Every tool of theirs, also one that a new version adds. A script's calls come through here too. */
export const AUTOMATION_GATE = defineExtension({
	name: tasksPlugin.id("automation-gate"),
	hooks: [
		hook(ToolTask, {
			beforeTool: async ({ name }) =>
				name.startsWith(AUTOMATION_TOOLS)
					? { block: "Only people use these automations here. Ask the owner to make or change it in Pi Roam." }
					: undefined,
		}),
	],
});
