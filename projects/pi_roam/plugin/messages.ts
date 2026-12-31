// The plugin's own words. The board's are its page's and the task rules'.
import { tasksPlugin } from "./plugin.ts";

export const messages = tasksPlugin.messages({
	en: {
		app: "Agent tasks",
		open: "Open",
		plugins: "Plugins",
		auth0: "Auth0",
		fork: "Fork from here",
		forking: "Forking…",
		forkFailed: "Couldn't fork this session. Try again.",
		forkBusy: "You're already forking a session. Try again when it's done.",
		forkNotAllowed: "You can't start sessions in this project.",
		forkNotFound: "Only the main agent's finished answers can be forked.",
		forked: "Forked here, in the same folder.",
		forkedFrom: "Open the original",
		seeSandboxes: "See the sandboxes",
		notReached: "Pi Roam can't be reached. Try again.",
	},
});
