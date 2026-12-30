// The page's own words. What it says about tasks comes from the task rules, in Python.
import { tasksPlugin } from "./plugin.ts";

export const messages = tasksPlugin.messages({
	en: {
		app: "Agent tasks",
		auth0: "Auth0",
		serviceOn: "Service: on",
		loading: "Loading tasks…",
		loadingTask: "Loading the task…",
		noTasks: "No tasks yet. Add one in Notion.",
		updated: (time: string) => `Last updated ${time}.`,
		notReached: "Pi Roam can't be reached. Try again.",
		back: "All tasks",
		title: "Title",
		status: "Status",
		description: "Description",
		notEditable: "This text can't be edited here. Edit it in Notion.",
		save: "Save",
		pullRequest: "Pull request",
		session: "Session",
		messages: "Messages",
		noMessages: "No messages yet.",
		reply: "Reply",
		send: "Send",
		conflict: "This task changed in Notion while you were editing. Your text is still here.",
		newVersion: "The new version:",
		useMine: "Use mine",
		useNew: "Use the new one",
	},
});
