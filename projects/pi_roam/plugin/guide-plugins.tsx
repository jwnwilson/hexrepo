// What the guide says about each plugin in the image. `scripts/check-image.sh` fails if one is missing here.
import {
	BuildIcon,
	CalendarMonthIcon,
	ChatBubbleIcon,
	DrawIcon,
	ImageIcon,
	TaskAltIcon,
	ViewAgendaIcon,
} from "@earendil-works/pi-roam/v1/web";
import type { ComponentType } from "react";
import { UsageIcon } from "./usage.tsx";

export type GuidePlugin = {
	/** As the plugin's own `plugin.json` has it. */
	readonly name: string;
	readonly title: string;
	readonly icon: ComponentType;
	readonly does: string;
	readonly use: readonly string[];
	/** What to ask an agent for. */
	readonly asks?: readonly string[];
	/** Its pane beside a session, as the coding app's addresses name it. */
	readonly pane?: string;
};

export const GUIDE: readonly GuidePlugin[] = [
	{
		name: "hexrepo.agent-tasks",
		title: "Agent tasks",
		icon: BuildIcon,
		does: "Has agents do the tasks on your Notion board, and shows that board here.",
		use: [
			"Open Agent tasks in the sidebar. Only the owner can.",
			"Set a task to To Do, and an agent starts on it. Answer its questions and approve its pull request on the board.",
			"It also adds Fork from here under each answer, to try something else from that point in a new session.",
			"Sandboxes shows which ones are free, and which sessions use the others.",
		],
	},
	{
		name: "superdao.automations",
		title: "Automations",
		icon: CalendarMonthIcon,
		does: "Starts agents at set times, or when another service calls a webhook.",
		use: [
			"Open Automations in the sidebar, then New automation. Choose the project, the time and the instructions.",
			"Use Run now to try it, and open a run to see what the agent did.",
			"Only the owner and a project's editors can make one, and agents can't. Each run costs as much as a session that you start yourself.",
		],
	},
	{
		name: "yassimba.whiteboard",
		title: "Whiteboard",
		icon: DrawIcon,
		does: "A shared drawing board for each session, where agents can draw too.",
		use: [
			"Open Whiteboards in the sidebar, then New whiteboard. In a session, press Whiteboard at the top right.",
			"If you don't see those, ask the owner to start the board. Everybody in the session can then draw on it.",
			"Select something on the board, and the agent knows what you mean by “this”.",
		],
		asks: ["Draw our plan on the whiteboard.", "Make this one blue."],
	},
	{
		name: "rcarmo.usage",
		title: "Usage",
		icon: UsageIcon,
		does: "Shows the tokens that each model used, and roughly what they cost.",
		use: [
			"Open Usage in the sidebar for all sessions. Only admins have that entry.",
			"Costs are estimates. The model's provider has the real ones.",
		],
	},
	{
		name: "rcarmo.goals",
		title: "Goals",
		icon: TaskAltIcon,
		does: "Keeps an agent working, turn after turn, until it meets an objective.",
		use: [
			"In a session, press + and choose Goals, then Set goal. Say what to reach, and how to check it.",
			"Set the limits: turns (12 if you change nothing), tokens or minutes. Each turn costs money.",
			"Ask for a new plan first, and keep it until the goal is met. The goal stops after three turns in a row that don't get further than before. Resume it to go on.",
			"Only people can start or resume a goal. Agents can pause or end one.",
		],
		pane: "rcarmo.goals.pane",
	},
	{
		name: "rcarmo.plan",
		title: "Plan",
		icon: ViewAgendaIcon,
		does: "A checklist for each session, so that you and the agent see what is done and what comes next.",
		use: [
			"In a session, press + and choose Plan. Edit the steps, then Save and send to have the agent go on with the next one.",
			"Agents can write the plan too, and tick off steps as they finish them.",
			"Everybody in the session shares the plan.",
		],
		asks: ["Make a plan for this, and wait for me before you start.", "Go on with the next step of the plan."],
		pane: "rcarmo.plan.pane",
	},
	{
		name: "rcarmo.images",
		title: "Images",
		icon: ImageIcon,
		does: "Lets agents resize, crop and convert the images in their session's folder.",
		use: [
			"It has no screen of its own. Ask for it in a session, with the names of your files.",
			"It reads JPEG, PNG, WebP, GIF, TIFF, AVIF and simple SVG files. A changed image is a new file, unless you ask to replace the old one.",
		],
		asks: [
			"Resize photos/cover.jpg to 1200 pixels wide.",
			"Crop portrait.png to a square of 256 pixels, for an avatar.",
			"Convert artwork.webp to PNG and keep it transparent.",
			"Turn icon.svg into a PNG of 192 by 192 pixels.",
			"Make a GIF from spritesheet.png, which has 4 columns and 2 rows.",
		],
	},
	{
		name: "andornaut.whisper-dictation",
		title: "Dictation",
		icon: ChatBubbleIcon,
		does: "Turns what you say into text in a session's message box.",
		use: [
			"Press the microphone in the message box, speak in English, and press it again. Correct the text before you send it.",
			"Stay in the session until the text appears, and stop before 10 minutes. Otherwise what you said is lost.",
			"The arrow beside the stop button sends the message at once.",
			"Your words stay on our own server, which keeps no recordings.",
		],
	},
];
