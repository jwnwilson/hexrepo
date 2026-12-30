// The task board's page, and what it may ask the server. The answers come from the task rules, in Python: columns,
// labels, hints and errors are theirs (projects/openhands/src/notion_station/board.py), so none are named here.
import {
	arr,
	bool,
	map,
	method,
	nullable,
	obj,
	opt,
	Server,
	type Static,
	str,
	union,
} from "@earendil-works/pi-roam/v1";
import { tasksPlugin } from "./plugin.ts";

export const BoardApp = tasksPlugin.app("board");

// Each `opt` below is only for the page in OpenHands so far. The server refuses an answer with a field it doesn't know.
const Card = obj({
	id: str(),
	title: str(),
	status: str(),
	note: str(),
	tags: opt(arr(str())),
	canArchive: opt(bool()),
});
export type Card = Static<typeof Card>;

/** `drop` is the status that dropping a card there sets, or null if nothing may be dropped. */
const Column = obj({ title: str(), drop: nullable(str()), cards: arr(Card) });
export type Column = Static<typeof Column>;

const BoardList = obj({
	isOn: bool(),
	notice: str(),
	columns: arr(Column),
	view: opt(obj({ name: str(), url: nullable(str()) })),
});
export type BoardList = Static<typeof BoardList>;

const Message = obj({
	id: str(),
	author: str(),
	writtenAt: str(),
	parts: arr(obj({ text: str(), link: nullable(str()) })),
	text: opt(str()),
});
export type Message = Static<typeof Message>;

const Attribute = obj({ name: str(), values: arr(obj({ text: str(), link: nullable(str()), isTag: bool() })) });

const TaskDetail = obj({
	id: str(),
	title: str(),
	status: str(),
	/** What the status may be changed to, and the one it has. */
	statuses: arr(str()),
	/** Null if the board can't edit it. */
	text: nullable(str()),
	/** Changes with the title, text and status. */
	version: str(),
	pullRequest: nullable(str()),
	conversation: nullable(str()),
	messages: arr(Message),
	reply: obj({ isOpen: bool(), hint: str() }),
	statusHints: opt(map(str())),
	readOnlyText: opt(nullable(str())),
	notionUrl: opt(nullable(str())),
	attributes: opt(arr(Attribute)),
	isArchived: opt(bool()),
	canArchive: opt(bool()),
	archiveHint: opt(str()),
});
export type TaskDetail = Static<typeof TaskDetail>;

/** Data, not a thrown error, whose words Pi Roam would show on the page whatever they are. */
const Problem = obj({ error: str(), message: str(), task: opt(TaskDetail) });
export type Problem = Static<typeof Problem>;

const Edit = obj({ id: str(), version: str(), title: opt(str()), status: opt(str()), text: opt(str()) });
export type Edit = Static<typeof Edit>;
const Move = obj({ id: str(), from: str(), to: str() });
export type Move = Static<typeof Move>;
/** `after` is the last message the owner saw, so that a second try isn't posted twice. */
const Reply = obj({ id: str(), text: str(), after: nullable(str()) });
export type Reply = Static<typeof Reply>;

export const Listed = union([obj({ ok: BoardList }), Problem]);
export const Opened = union([obj({ ok: TaskDetail }), Problem]);
const Moved = union([obj({ ok: obj({}) }), Problem]);
export type Answers = { list: Static<typeof Listed>; task: Static<typeof Opened>; moved: Static<typeof Moved> };
export type Answer<Name extends keyof Answers> = Answers[Name];

/** Only Pi Roam's owner may hold it (`server.ts`). */
export const TaskBoard = tasksPlugin.remote("task-board", {
	version: 1,
	params: {},
	hostAddress: () => Server(),
	admission: obj({}),
	state: {},
	methods: {
		list: method(obj({}), Listed),
		read: method(obj({ id: str() }), Opened),
		save: method(Edit, Opened),
		move: method(Move, Moved),
		reply: method(Reply, Opened),
	},
});
