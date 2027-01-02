// The breakdown against a real Pi Roam with the real Usage plugin, whose ledger it reads.
import assert from "node:assert/strict";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { after, before, it } from "node:test";
import {
	admin,
	BACKGROUND_CONTEXT as context,
	editor,
	idOf,
	type PersonId,
	type PiRoamPrincipal,
	type ThingId,
	ThingsList,
	until,
	Workspace,
	type WorkspaceId,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { Project } from "@earendil-works/pi-roam/v1/coding";
import { makeWorkspace, Things } from "@earendil-works/pi-roam/v1/server";
import { SessionWorkspace } from "@earendil-works/pi-roam/v1/sessions";
import { owner, type PagePerson, person, thingsStore, within } from "@earendil-works/pi-roam/v1/testing";
import { UsageAdmin } from "rcarmo-plugins/plugins/usage/contract.ts";
import { type Breakdown, UsageKind, type UsageRow } from "../contract.ts";
import { sessionFor } from "../sessions.ts";
import { rememberSessions } from "../usage-breakdown.ts";
import { reportOf } from "../usage-report.ts";
import { eventually, piOf, rcarmo, startWorld, type World } from "./world.ts";

let world: World;
let pi: WorkspaceId;
type Place = { readonly world: World; readonly thing: ThingId };
let place: Place;
let boss: PagePerson;
const ledger = () => join(world.server.dataDir, "usage/ledger.sqlite");
const today = (daysAgo = 0) => new Date(Date.now() - daysAgo * 86_400_000).toISOString().slice(0, 10);

/** All tests share it, so each looks only at its own sessions. */
before(async () => {
	world = await startWorld(["Done"], [await rcarmo()]);
	pi = await world.root(piOf);
	boss = await owner(world.server, context);
	place = { world, thing: await usageIn(world, boss) };
});
after(() => world?.close());

/** As somebody who may see it, because it isn't there for others. */
const usageIn = ({ server }: World, principal: PiRoamPrincipal): Promise<ThingId> =>
	server.host.root(
		async (ctx) => {
			const { list } = await ctx.get(ThingsList, { workspace: await piOf(ctx), kind: UsageKind.name, from: "" });
			const { rows } = await until(list, ({ rows }) => rows.length > 0, within("Usage", ctx));
			return idOf(UsageKind, rows[0]!)!;
		},
		context,
		{ principal },
	);

const project = (name: string) =>
	world.root(async (ctx) => {
		const made = { workspace: pi, name, by: { kind: "manual" } as const, input: { folder: world.folder } };
		return (await makeWorkspace(await ctx.get(Things, {}), Project, made, ctx)).workspace;
	});

const session = (name: string, workspace: WorkspaceId, by: PersonId) =>
	world.root(async (ctx) => {
		const made = { workspace, name, by: { kind: "person", person: by } as const, input: { model: null } };
		return (await makeWorkspace(await ctx.get(Things, {}), SessionWorkspace, made, ctx)).workspace;
	});

/** As the Usage plugin counts it. */
function count(session: string, cost: number, day = today()): void {
	const database = new DatabaseSync(ledger());
	database
		.prepare(
			"INSERT INTO daily_usage(day, session, provider, model, total, cost) VALUES (?, ?, 'faux', 'one', 10, ?)",
		)
		.run(day, session, cost);
	database.close();
}

const remember = () => rememberSessions(world.server.host, world.server.dataDir, context);

const rowsFor = async (...asked: Parameters<typeof breakdownOf>): Promise<UsageRow[] | null> =>
	(await breakdownOf(...asked))?.rows ?? null;

async function breakdownOf(
	principal: PiRoamPrincipal,
	days: 7 | 30 = 7,
	{ world: { server }, thing }: Place = place,
): Promise<Breakdown | null> {
	return server.host.root(
		async (ctx) => {
			const held = await ctx.get(UsageKind.contract, { workspace: await piOf(ctx), thing });
			const reader = withTicks(held, "read");
			assert.ok(reader, "may not read it");
			return (await reader.breakdown({ days }, ctx)).found;
		},
		context,
		{ principal },
	);
}

function rowOf(rows: readonly UsageRow[] | null, id: string): UsageRow {
	const row = rows?.find(({ session }) => session === id);
	assert.ok(row, "no such session");
	return row;
}

/** Sums of fractions differ in the last digit by their order, and the charts show no tokens for thinking. */
const rounded = (value: unknown) =>
	JSON.parse(
		JSON.stringify(value, (key, one) =>
			key === "reasoning" ? undefined : typeof one === "number" ? Number(one.toFixed(6)) : one,
		),
	);
const byRoute = (series: readonly { readonly provider: string; readonly model: string }[]) =>
	rounded(
		series.toSorted((one, other) => `${one.provider}/${one.model}`.localeCompare(`${other.provider}/${other.model}`)),
	);

const archive = async (workspace: WorkspaceId, parent: WorkspaceId) => {
	const things = await thingsStore(world.server.host, context);
	await things.setArchived({ workspace, parent, archived: true }, context);
};

it("tells the project and starter of what the Usage plugin counted", async () => {
	const sam = await person(world.server, { name: "Sam" }, context);
	const shop = await project("Shop");
	const words = { text: "Go", title: "HEX-1 - Footer", project: "Hexrepo" };
	await world.ask({ ask: "start", conversation: "c1", folder: join(world.folder, "c1"), ...words });
	await world.ended("c1");
	const task = (await world.root((ctx) => sessionFor("c1", ctx)))!;
	const hers = await session("Map", shop, sam.person);
	const mine = await session("Loose", pi, boss.person);
	count(hers, 2);
	count(hers, 5, today(7));
	count(mine, 1);
	count("gone", 3);

	// The plugin counts a turn a moment after it ended
	const rows = await eventually(async () => {
		const found = (await rowsFor(boss))!;
		assert.ok(found.some(({ session }) => session === task));
		return found;
	});

	const of = (id: string) => {
		const { name, isOpen, project, starter, cost } = rowOf(rows, id);
		const place = "name" in project ? project.name : project.kind;
		return [name, isOpen, place, "name" in starter ? starter.name : starter.kind, cost];
	};
	assert.deepEqual(of(hers), ["Map", true, "Shop", "Sam", 2]);
	assert.deepEqual(of(mine), ["Loose", true, "none", boss.name, 1]);
	assert.deepEqual(of("gone"), ["", false, "unknown", "unknown", 3]);
	assert.deepEqual(of(task).slice(0, 4), ["HEX-1 - Footer", true, "Hexrepo", "task"]);
	assert.ok(rowOf(rows, task).tokens > 0, "the real turn has tokens");
	assert.equal(rowOf(await rowsFor(boss, 30), hers).cost, 7);
});

it("gives the charts what the Usage plugin gives them, and only what a filter leaves", async () => {
	const [one, other] = ["charts1", "charts2"];
	const database = new DatabaseSync(ledger());
	const add = database.prepare(
		`INSERT INTO daily_usage(day, session, provider, model, batches, cache_batches, input, output, cache_read,
			cache_write, total, cost) VALUES (?, ?, ?, ?, ?, ?, ?, 20, 700, 200, ?, 0.5)`,
	);
	add.run(today(), one, "openrouter", "lab/large", 2, 2, 100, 1020);
	add.run(today(3), one, "openrouter", "lab/large", 1, 1, 300, 1220);
	// It doesn't say what came from the cache
	add.run(today(3), other, "faux", "two", 3, 0, 50, 970);
	// Before the first day, and another day than the first of the 30
	add.run(today(7), other, "faux", "two", 1, 1, 50, 970);
	const miss = database.prepare(
		`INSERT INTO cache_rebills(id, session, conversation, entry_id, timestamp, provider, model, prev_prompt, rebilled,
			cache_read, extra_cost) VALUES (?, ?, 'c', 1, ?, 'faux', 'two', 9000, 8000, 10, 0.1)`,
	);
	miss.run("m1", one, Date.now());
	miss.run("m2", other, Date.now() - 1000);
	// From before the plugin counted
	miss.run("m4", "charts3", Date.now() - 2000);
	miss.run("m3", other, Date.now() - 8 * 86_400_000);
	database.close();

	for (const days of [7, 30] as const) {
		const found = (await breakdownOf(boss, days))!;
		const ours = reportOf(found, { project: "", person: "" });
		const theirs = await world.server.host.root(
			async (ctx) => (await ctx.get(UsageAdmin, {})).queryUsage({ scope: "instance", windowDays: days }, ctx),
			context,
			{ principal: boss },
		);

		assert.deepEqual([ours.startDate, ours.endDate], [theirs.startDate, theirs.endDate]);
		assert.deepEqual(rounded(ours.days), rounded(theirs.days));
		assert.deepEqual(rounded(ours.totals), rounded(theirs.totals));
		assert.deepEqual(byRoute(ours.series), byRoute(theirs.series));
		assert.deepEqual(
			ours.cacheRebills.map(({ id }) => id),
			theirs.cacheRebills.map(({ id }) => id),
		);
	}

	const found = (await breakdownOf(boss))!;
	/** As if it were in a project that is chosen. */
	const only = (chosen: string) => {
		const project = { kind: "known", id: "p", name: "" } as const;
		const rows = found.rows.map((row) => (row.session === chosen ? { ...row, project } : row));
		return reportOf({ ...found, rows }, { project: "known:p", person: "" });
	};
	const mine = only(one);
	assert.deepEqual(
		mine.days.map(({ total }) => total),
		[0, 0, 0, 1220, 0, 0, 1020],
	);
	assert.deepEqual(
		mine.series.map(({ provider, model, total }) => [provider, model, total]),
		[["openrouter", "lab/large", 2240]],
	);
	const others = only(other);
	// Nothing used isn't the same as nothing known
	assert.deepEqual([others.days[6]?.observed, others.days[6]?.total], [true, 0]);
	assert.equal(mine.totals.hitRatePercent, 63.64);
	assert.deepEqual(
		mine.cacheRebills.map(({ id }) => id),
		["m1"],
	);
});

it("still knows a session that was archived, and forgets it once its use is gone", async () => {
	const shop = await project("Shop");
	const old = await session("Map", shop, boss.person);
	const gone = await project("Gone");
	const within = await session("Inside", gone, boss.person);
	count(old, 2);
	count(within, 1);
	await remember();
	await archive(old, shop);
	await archive(gone, pi);
	const before = Date.now();
	await remember();
	assert.ok(Date.now() - before < 5000, "waits for no session that can't be read");

	const row = rowOf(await rowsFor(boss), old);
	assert.deepEqual(
		[row.name, row.isOpen, row.project, row.starter],
		["Map", false, { kind: "known", id: shop, name: "Shop" }, { kind: "person", id: boss.person, name: boss.name }],
	);

	const inside = rowOf(await rowsFor(boss), within);
	assert.deepEqual([inside.isOpen, inside.project], [false, { kind: "known", id: gone, name: "Gone" }]);

	const database = new DatabaseSync(ledger());
	database.exec("DELETE FROM daily_usage");
	database.close();
	await remember();
	count(old, 2);
	assert.equal(rowOf(await rowsFor(boss), old).project.kind, "unknown");
});

it("follows a session that is renamed or moved to another project", async () => {
	const [shop, other] = [await project("Shop"), await project("Other")];
	const moved = await session("Map", shop, boss.person);
	count(moved, 2);
	await remember();
	await world.root(async (ctx) => {
		const place = await ctx.get(Workspace, { workspace: moved });
		await withTicks(place, "rename")!.setName({ name: "Better map" }, ctx);
		const from = await ctx.get(Workspace, { workspace: shop });
		await withTicks(from, "move")!.moveWorkspace({ workspace: moved, to: other }, ctx);
	});
	await remember();

	const row = rowOf(await rowsFor(boss), moved);
	assert.deepEqual([row.name, row.project], ["Better map", { kind: "known", id: other, name: "Other" }]);
});

it("keeps the starter of a session after their role in it is gone", async () => {
	const ann = await person(world.server, { name: "Ann" }, context);
	const hers = await session("Map", await project("Shop"), ann.person);
	count(hers, 2);
	await remember();
	const things = await thingsStore(world.server.host, context);
	await things.unsetRole({ workspace: hers, party: { kind: "person", person: ann.person } }, context);
	await remember();

	assert.deepEqual(rowOf(await rowsFor(boss), hers).starter, { kind: "person", id: ann.person, name: "Ann" });
});

it("calls a renamed project by its new name for archived sessions too", async () => {
	const shop = await project("Old name");
	const [old, live] = [await session("Map", shop, boss.person), await session("Cart", shop, boss.person)];
	count(old, 2);
	count(live, 1);
	await remember();
	await archive(old, shop);
	await world.root(async (ctx) => {
		const place = await ctx.get(Workspace, { workspace: shop });
		await withTicks(place, "rename")!.setName({ name: "New name" }, ctx);
	});
	await remember();

	const rows = await rowsFor(boss);
	const renamed = { kind: "known", id: shop, name: "New name" };
	assert.deepEqual([rowOf(rows, old).project, rowOf(rows, live).project], [renamed, renamed]);
});

it("is for admins of the whole Pi Roam, and not of the Usage item alone", async () => {
	const used = await session("Map", await project("Shop"), boss.person);
	count(used, 2);
	const friend = await person(world.server, { name: "Ann", in: [pi], role: admin }, context);
	const other = await person(world.server, { name: "Kim", in: [pi], role: editor }, context);

	assert.equal(rowOf(await rowsFor(friend), used).name, "Map");
	await assert.rejects(rowsFor(other));

	const things = await thingsStore(world.server.host, context);
	const party = { kind: "person", person: other.person } as const;
	await things.setRole(
		{ workspace: pi, thing: place.thing, party, role: admin, by: { kind: "manual" }, source: { kind: "manual" } },
		context,
	);
	assert.equal(await rowsFor(other), null);
});

it("has no breakdown without the Usage plugin", async () => {
	const plain = await startWorld();
	try {
		const me = await owner(plain.server, context);
		assert.equal(await rowsFor(me, 7, { world: plain, thing: await usageIn(plain, me) }), null);
	} finally {
		await plain.close();
	}
});
