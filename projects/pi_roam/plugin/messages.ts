// The plugin's own words. The board's are its page's and the task rules'.
import { tasksPlugin } from "./plugin.ts";

export const messages = tasksPlugin.messages({
	en: {
		app: "Agent tasks",
		open: "Open",
		plugins: "Plugins",
		auth0: "Auth0",
		notReached: "Pi Roam can't be reached. Try again.",
	},
});
