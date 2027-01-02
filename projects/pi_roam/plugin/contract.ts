// What the pages hold. The task board's requests and answers are the task rules' own, in Python
// (projects/openhands/src/harness_helper/domain/task_board.py), which check every request. So none are described here.
import {
	admin,
	arr,
	bool,
	int,
	lit,
	method,
	nul,
	num,
	obj,
	oneOf,
	Server,
	Session,
	SessionId,
	type Static,
	str,
	union,
	unknown,
	viewer,
	WorkspaceId,
} from "@earendil-works/pi-roam/v1";
import { MachineId } from "@earendil-works/pi-roam/v1/environments";
import { SessionWorkspace } from "@earendil-works/pi-roam/v1/sessions";
import type { EntryId } from "@earendil-works/pi-roam/v1/worker";
import { messages } from "./messages.ts";
import { tasksPlugin } from "./plugin.ts";

/** The board in the coding app's sidebar. Pi Roam makes the only one, which nobody can move or remove. It holds nothing. */
export const BoardKind = tasksPlugin.thing("board", {
	version: 1,
	seed: { name: "Agent tasks", input: {} },
	state: {},
	ticks: { read: { label: messages.message("open"), for: "people", gives: [], atLeast: admin } },
});
export const BoardView = tasksPlugin.view("board");

/** What one session and model used on one day, in UTC. */
export const UsageDay = obj({
	day: str(),
	batches: num(),
	/** Those of them that say what came from the cache. */
	cacheBatches: num(),
	input: num(),
	output: num(),
	cacheRead: num(),
	cacheWrite: num(),
	tokens: num(),
	/** In US dollars, as the Usage plugin estimates it. */
	cost: num(),
});
export type UsageDay = Static<typeof UsageDay>;

/** A prompt that was paid for again, because the cache no longer had it. */
export const CacheMiss = obj({
	id: str(),
	session: str(),
	timestamp: num(),
	provider: str(),
	model: str(),
	prevPromptTokens: num(),
	reBilledTokens: num(),
	cacheReadTokens: num(),
	estimatedExtraCost: num(),
});
export type CacheMiss = Static<typeof CacheMiss>;

/** The tokens of one session and model. */
export const UsageRow = obj({
	session: str(),
	/** Empty for one that the plugin knows nothing of. */
	name: str(),
	/** Whether a link to it works. */
	isOpen: bool(),
	/** `unknown`: archived or deleted before the plugin could note it. */
	project: union([obj({ kind: lit("known"), id: str(), name: str() }), obj({ kind: oneOf("none", "unknown") })]),
	/** `task`: the task rules, for a task on the board. `other`: an agent or a plugin. */
	starter: union([
		obj({ kind: lit("person"), id: str(), name: str() }),
		obj({ kind: oneOf("task", "other", "unknown") }),
	]),
	/** With its provider, such as `anthropic/claude-opus`. */
	model: str(),
	/** All of `days` together. */
	tokens: num(),
	cost: num(),
	days: arr(UsageDay),
});
export type UsageRow = Static<typeof UsageRow>;

/** The Usage plugin's pane, as a page in the coding app's sidebar. Like the board, there is one, and it holds nothing. */
const UsageKindV1 = tasksPlugin.thing("usage", {
	version: 1,
	seed: { name: "Usage", input: {} },
	state: {},
	ticks: { read: { label: messages.message("open"), for: "people", gives: [], atLeast: admin } },
});
export const UsageDays = union([lit(7), lit(30)]);
export const Breakdown = obj({
	/** How many days it covers. */
	days: UsageDays,
	/** Today, in UTC. */
	lastDay: str(),
	rows: arr(UsageRow),
	misses: arr(CacheMiss),
});
export type Breakdown = Static<typeof Breakdown>;
/** Says for which projects and people the tokens were. `null` without the Usage plugin. */
export const UsageKind = UsageKindV1.evolve((edit) =>
	edit
		.addMethod("breakdown", obj({ days: UsageDays }), obj({ found: union([Breakdown, nul()]) }))
		.changeTick("read", { gives: ["breakdown"] }),
);
export const UsageView = tasksPlugin.view("usage");

/**
 * What each plugin does and how to use it. Like the board, there is one, and it holds nothing. Friends may read it too:
 * they find it among the things that their project inherits.
 */
export const GuideKind = tasksPlugin.thing("plugin-guide", {
	version: 1,
	seed: { name: "Plugin guide", input: {} },
	state: {},
	ticks: { read: { label: messages.message("open"), for: "people", gives: [], atLeast: viewer } },
});
export const GuideView = tasksPlugin.view("plugin-guide");

/**
 * The skills on this machine, as a tree to browse, search and edit. Like the board, there is one, and it holds nothing.
 * Only Pi Roam's owner may open it (`SkillTree` admits the owner alone).
 */
export const SkillsKind = tasksPlugin.thing("skills", {
	version: 1,
	seed: { name: "Skills", input: {} },
	state: {},
	ticks: { read: { label: messages.message("open"), for: "people", gives: [], atLeast: admin } },
});
export const SkillsView = tasksPlugin.view("skills");

/** A folder the skills are read from, by its name for people and its full path. */
export const SkillRootRow = obj({ label: str(), path: str() });
export type SkillRootRow = Static<typeof SkillRootRow>;
/** A file or folder in a skill folder: its name, full path and kind. */
export const SkillEntryRow = obj({ name: str(), path: str(), kind: oneOf("file", "directory") });
export type SkillEntryRow = Static<typeof SkillEntryRow>;
/** A name that a search found, with the root it is under. */
export const SkillFound = obj({ name: str(), path: str(), root: str() });
export type SkillFound = Static<typeof SkillFound>;
/** Why the server would not do what was asked, in words to show. */
const Refused = obj({ kind: lit("refused"), message: str() });

/** What a file holds and the hash a save must match. */
export const SkillText = union([obj({ kind: lit("text"), text: str(), hash: str() }), Refused]);
/** How a save went: saved (with the new hash), or another change came first (with the current hash). */
export const SkillSaved = union([
	obj({ kind: lit("saved"), hash: str() }),
	obj({ kind: lit("conflict"), hash: str() }),
	Refused,
]);

/** The skill folders and what is in them, for Pi Roam's owner only. */
export const SkillTree = tasksPlugin.remote("skill-tree", {
	version: 1,
	params: {},
	hostAddress: () => Server(),
	admission: obj({}),
	state: {},
	methods: {
		roots: method(obj({}), obj({ roots: arr(SkillRootRow) })),
		list: method(obj({ path: str() }), union([obj({ kind: lit("listed"), entries: arr(SkillEntryRow) }), Refused])),
		read: method(obj({ path: str() }), SkillText),
		save: method(obj({ path: str(), text: str(), base: str() }), SkillSaved),
		find: method(obj({ query: str() }), obj({ found: arr(SkillFound) })),
		/** Whether the skill's checkout is the configured repository, so a change can be offered as a pull request. */
		repo: method(obj({ path: str() }), obj({ configured: bool() })),
		/** Opens a draft pull request for a saved skill file, if it may be (`skills-repo.ts`). */
		propose: method(obj({ path: str(), saved: str() }), union([obj({ kind: lit("opened"), url: str() }), Refused])),
	},
});

/** Every session that the reader may open, the latest first. */
export const RecentSessions = tasksPlugin.selection("recent-sessions", {
	kinds: [SessionWorkspace],
	depth: "everything",
	sort: [{ by: "touchedAt", dir: "desc" }],
});

/** Why there is no answer. Data, not a thrown error, whose words Pi Roam would show on the page whatever they are. */
export type Problem = { readonly error: string; readonly message: string };

/** Only Pi Roam's owner may hold it (`server.ts`). */
export const TaskBoard = tasksPlugin.remote("task-board", {
	version: 2,
	params: {},
	hostAddress: () => Server(),
	admission: obj({}),
	state: {},
	methods: { ask: method(obj({ request: unknown() }), unknown()) },
});

const Id = int<EntryId>({ min: 1 });
const Pairs = arr(obj({ from: Id, to: Id }));

/** A session's history, on its own worker. Only for the server, which copies one session's into another. */
export const SessionHistory = tasksPlugin.remote("session-history", {
	version: 1,
	params: { session: SessionId },
	hostAddress: ({ session }) => Session({ session }),
	admission: obj({}),
	methods: {
		findAnswer: method(obj({ answeredAt: int({ min: 0 }) }), union([Id, nul()])),
		read: method(obj({ after: union([Id, nul()]), upTo: Id }), obj({ entries: unknown(), isLast: bool() })),
		write: method(obj({ copied: Pairs, entries: unknown() }), Pairs),
		writeNote: method(obj({ from: SessionId, last: Id }), nul()),
	},
});

const Forked = union([
	obj({ session: SessionId }),
	obj({ error: oneOf("not_found", "not_allowed", "busy", "failed") }),
]);
export type Forked = Static<typeof Forked>;

/** Forks a session from an answer, for a person who can read it and may start sessions in its project (`forks.ts`). */
export const SessionForks = tasksPlugin.remote("session-forks", {
	version: 1,
	params: {},
	hostAddress: () => Server(),
	admission: obj({}),
	state: {},
	methods: { fork: method(obj({ session: SessionId, answeredAt: int({ min: 0 }) }), Forked) },
});

/**
 * A message in the inbox of a task's owner, for a week. Marking it as done only clears it there: it tells no agent, and
 * approves nothing. `missed` are the owners in Notion that it couldn't reach.
 */
export const TaskNotice = tasksPlugin.request("notice", {
	version: 1,
	input: obj({ title: str(), task: str(), pull: str(), session: union([SessionId, nul()]), missed: str() }),
	answeredBy: { atLeast: viewer },
	describe: ({ title }) => title,
});

/** What a fork's transcript shows after the copied messages. */
export const ForkNote = tasksPlugin.entry<{ readonly from: SessionId }>("fork");

export const SandboxState = oneOf("free", "in_use", "cleaning", "unreachable");
const SANDBOX = {
	name: str(),
	state: SandboxState,
	/** Where its previews are. */
	address: str(),
};
const SandboxV1 = obj({ ...SANDBOX, sessions: arr(obj({ id: WorkspaceId, name: str() })) });

/** A session that uses a sandbox, or waits for one. */
const SANDBOX_SESSION = {
	id: WorkspaceId,
	name: str(),
	/** Its project's name, or empty if the reader may not see that. */
	project: str(),
	/** Who started it, or empty if that wasn't a person. */
	by: str(),
	/** Whether the task rules started it, for a task on the board. */
	isTask: bool(),
	/** Since when it uses the sandbox, or waits. 0 if nobody knows. */
	since: int(),
};
export const SandboxSession = obj(SANDBOX_SESSION);
export type SandboxSession = Static<typeof SandboxSession>;

/** A sandbox and the sessions that use it. */
export const Sandbox = obj({
	...SANDBOX,
	/** Only those that the reader may see. So a sandbox can be in use without any. */
	sessions: arr(SandboxSession),
});
export type Sandbox = Static<typeof Sandbox>;

/** Tasks that can't start until a sandbox is free, the next one first. `id` is the one on the board. */
export const WaitingTasks = arr(obj({ id: str(), name: str(), since: int() }));
export type WaitingTask = Static<typeof WaitingTasks>[number];

/** Who waits for a sandbox. `others` is how many more there are that the reader may not see. */
export const Waiting = obj({ tasks: WaitingTasks, sessions: arr(SandboxSession), others: int() });
export type Waiting = Static<typeof Waiting>;

/**
 * The sandboxes among the SSH machines of its own project. An administrator can make one, and a friend is one in the
 * projects that they make. So `sandboxes.ts` uses only the owner's, and any other stays empty.
 */
const SandboxesKindV1 = tasksPlugin.thing("sandboxes", {
	version: 1,
	make: { atLeast: admin, for: "people" },
	input: obj({}),
	state: { sandboxes: arr(SandboxV1) },
	ticks: { read: { label: messages.message("seeSandboxes"), for: "people", gives: ["sandboxes"], atLeast: viewer } },
});

const Granted = obj({ granted: lit(true) });
const REFUSED = { granted: lit(false), sandbox: str() };
/** Sandboxes that a session could use. */
export const FreeSandboxes = arr(obj({ name: str(), machine: MachineId }));
export type FreeSandboxes = Static<typeof FreeSandboxes>;
const FREE = { free: FreeSandboxes };
// Exactly as it was, or a page from before can't read it
const ClaimedV2 = union([Granted, obj({ ...REFUSED, reason: oneOf("in_use", "cleaning"), ...FREE })]);

/**
 * Whether a session may use a machine. `free` are sandboxes that it could use instead. `taken`: the owner took it from
 * this session, which hears so once. Then `free` has it too, if it is free again.
 */
export const Claimed = union([Granted, obj({ ...REFUSED, reason: oneOf("in_use", "cleaning", "taken"), ...FREE })]);
export type Claimed = Static<typeof Claimed>;

/** Its agents hold it too, which puts the gate in `worker.ts` on their tools. */
export const SandboxesKindV2 = SandboxesKindV1.evolve(
	(edit) =>
		edit
			.addMethod("claim", obj({ machine: MachineId }), ClaimedV2)
			.addTick("work", { label: messages.message("workInSandboxes"), gives: ["claim"] }),
	{ for: { work: "agents" }, atLeast: { work: viewer } },
);
const Freed = union([obj({ ok: lit(true) }), obj({ error: oneOf("not_allowed", "not_held", "not_stopped") })]);
export type Freed = Static<typeof Freed>;

/** Lets the owner take a sandbox from a session, and shows who waits for one. */
export const SandboxesKindV3 = SandboxesKindV2.evolve(
	(edit) =>
		edit
			.state("sandboxes", arr(Sandbox))
			.addState("waiting", Waiting)
			.method("claim", obj({ machine: MachineId }), Claimed)
			.changeTick("read", { gives: ["sandboxes", "waiting"] })
			.addMethod("free", obj({ name: str(), session: WorkspaceId }), Freed)
			.addTick("manage", { label: messages.message("manageSandboxes"), gives: ["free"] }),
	{ for: { manage: "people" }, atLeast: { manage: admin } },
);

const MEASURED = union([int(), nul()]);
const SETTINGS = { number: int(), memoryGb: int(), cpus: int() };
/** How many sandboxes there are, and what each may use. Who sets them checks the limits. */
export const PoolSettings = obj(SETTINGS);
export type PoolSettings = Static<typeof PoolSettings>;
/** What the sandbox manager says. */
export const Pool = obj({
	settings: PoolSettings,
	nodeMemoryGb: num(),
	/** What everything else there uses. */
	otherMemoryGb: num(),
	sandboxes: arr(
		obj({
			name: str(),
			isReady: bool(),
			/** Or it gets the new size when it restarts. */
			isUpToDate: bool(),
			/** Its own limit now. */
			memoryGb: MEASURED,
			memoryUsedMb: MEASURED,
			/** Its containers, which have a limit of their own. */
			dockerMemoryUsedMb: MEASURED,
		}),
	),
});
export type Pool = Static<typeof Pool>;
export type PoolSandbox = Pool["sandboxes"][number];

export const Managed = union([obj({ ok: lit(true) }), obj({ error: oneOf("not_allowed", "in_use", "unavailable") })]);
export type Managed = Static<typeof Managed>;

/** Shows what the sandboxes use, and lets the owner restart and resize them. */
const SandboxesKindV4 = SandboxesKindV3.evolve((edit) =>
	edit
		/** Nothing while the sandbox manager doesn't answer. */
		.addState("pool", union([Pool, nul()]))
		.changeTick("read", { gives: ["sandboxes", "waiting", "pool"] })
		.addMethod("restart", obj({ name: str() }), Managed)
		.addMethod("configure", PoolSettings, Managed)
		.changeTick("manage", { gives: ["free", "restart", "configure"] }),
);

/** Tells a restart from a clean-up, which are both `cleaning` in `sandboxes`. */
const SandboxesKindV5 = SandboxesKindV4.evolve((edit) =>
	edit
		/** The names of those that restart now. */
		.addState("restarting", arr(str()))
		.changeTick("read", { gives: ["sandboxes", "waiting", "pool", "restarting"] }),
);

/** Tells an agent without a machine where it could work. */
export const SandboxesKind = SandboxesKindV5.evolve((edit) =>
	edit.addMethod("listFree", obj({}), FreeSandboxes).changeTick("work", { gives: ["claim", "listFree"] }),
);
export const SandboxesView = tasksPlugin.view("sandboxes");
