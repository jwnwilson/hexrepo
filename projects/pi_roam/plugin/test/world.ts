// A real Pi Roam server with this plugin and a stand-in for Claude, which gives the answers in `script` in turn.
import assert from "node:assert/strict";
import { cp, mkdtemp, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import {
	type Ctx,
	BACKGROUND_CONTEXT as context,
	idOf,
	type PiRoamPrincipal,
	ThingsList,
	until,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { Things } from "@earendil-works/pi-roam/v1/server";
import { SessionDefaultsKind } from "@earendil-works/pi-roam/v1/sessions";
import {
	ids,
	owner,
	TEST_MODEL_PROVIDER,
	type TestServer,
	testModelProvider,
	testServer,
	within,
} from "@earendil-works/pi-roam/v1/testing";
import { BoardKind } from "../contract.ts";
import { type Answer, answerQuestion } from "../sessions.ts";

const SOURCE = fileURLToPath(new URL("../", import.meta.url));
const newFolder = () => mkdtemp(join(tmpdir(), "agent-tasks-"));

/**
 * As in the image: Pi Roam refuses a plugin that has Pi Roam itself inside its folder. Of Rui Carmo's package it has only
 * what the Usage page's charts need.
 */
export async function installed(): Promise<string> {
	const target = join(await newFolder(), "agent-tasks");
	const left = ["node_modules", "test", "package-lock.json"].map((name) => join(SOURCE, name));
	await cp(SOURCE, target, { recursive: true, filter: (path) => !left.includes(path) });
	const charts = join(target, "node_modules/rcarmo-plugins");
	for (const folder of ["plugins/usage", "shared"]) {
		await cp(join(SOURCE, "node_modules/rcarmo-plugins", folder), join(charts, folder), { recursive: true });
	}
	await cp(join(SOURCE, "../image/rcarmo/package.json"), join(charts, "package.json"));
	return target;
}

/**
 * The Automations plugin, at the commit the image has. Copied, because Pi Roam loads no plugin from `node_modules`. Its
 * own packages lie beside ours here, but inside its folder in the image.
 */
export async function automations(): Promise<string> {
	const target = join(await newFolder(), "automations");
	const packages = join(SOURCE, "node_modules");
	await cp(join(packages, "pi-roam-plugins/automations"), target, { recursive: true });
	for (const name of ["rrule", "tslib"]) {
		await cp(join(packages, name), join(target, "node_modules", name), { recursive: true });
	}
	return target;
}

/** The dictation plugin as the image has it: with its icons beside it, and without its tools for agents. */
export async function dictation(): Promise<string> {
	const target = join(await newFolder(), "whisper-dictation");
	const plugin = join(SOURCE, "node_modules/@andornaut/pi-roam-whisper-dictation");
	const icons = "node_modules/@earendil-works/elanor-icons-react";
	await cp(plugin, target, { recursive: true, filter: (path) => path !== join(plugin, "worker.ts") });
	await cp(join(SOURCE, icons), join(target, icons), { recursive: true });
	return target;
}

/**
 * Rui Carmo's plugins, at the commit the image has and laid out as there: they import from a folder beside them, and the
 * list of plugins is the image's own. They find their packages beside them too.
 */
export async function rcarmo(): Promise<string> {
	const target = join(await newFolder(), "rcarmo");
	const packages = join(SOURCE, "node_modules");
	const manifest = join(SOURCE, "../image/rcarmo/package.json");
	const { chord } = JSON.parse(await readFile(manifest, "utf8"));
	const lock = JSON.parse(await readFile(join(SOURCE, "../image/rcarmo/package-lock.json"), "utf8"));
	for (const folder of [...chord.plugins, "shared"]) {
		await cp(join(packages, "rcarmo-plugins", folder), join(target, folder), { recursive: true });
	}
	for (const path of Object.keys(lock.packages).filter((path) => path !== "")) {
		await cp(join(SOURCE, path), join(target, path), { recursive: true });
	}
	await cp(manifest, join(target, "package.json"));
	return target;
}

export const piOf = async (ctx: Ctx<PiRoamPrincipal>) => (await ctx.get(Things, {})).pi({}, ctx);

/** The only board there is. */
export async function boardIn(ctx: Ctx<PiRoamPrincipal>) {
	const { list } = await ctx.get(ThingsList, { workspace: await piOf(ctx), kind: BoardKind.name, from: "" });
	const { rows } = await until(list, ({ rows }) => rows.length > 0, within("the board", ctx));
	assert.equal(rows.length, 1);
	return idOf(BoardKind, rows[0]!)!;
}

type Root = <T>(fn: (ctx: Ctx<PiRoamPrincipal>) => Promise<T>) => Promise<T>;

export type World = {
	readonly server: TestServer;
	readonly folder: string;
	readonly root: Root;
	ask(question: unknown): Promise<Answer>;
	/** Asks for the status until it is one of an ended turn. */
	ended(conversation: string): Promise<Answer>;
	restart(): Promise<World>;
	close(): Promise<void>;
};

/** What `attempt` answers once it no longer throws, within ten seconds. */
export async function eventually<T>(attempt: () => Promise<T>): Promise<T> {
	const deadline = Date.now() + 10_000;
	for (;;) {
		try {
			return await attempt();
		} catch (error) {
			if (Date.now() > deadline) throw error;
		}
		await new Promise((resolve) => setTimeout(resolve, 50));
	}
}

export function worldOn(server: TestServer, folder: string): World {
	const root: Root = (fn) => server.host.root(fn, context);
	const ask = (question: unknown) => answerQuestion(question, server.host, context);
	return {
		server,
		folder,
		root,
		ask,
		async ended(conversation) {
			return eventually(async () => {
				const answer = await ask({ ask: "status", conversation });
				assert.notDeepEqual(answer, { ok: "running" });
				return answer;
			});
		},
		restart: async () => worldOn(await server.restart(context), folder),
		close: () => server.close(context),
	};
}

/** Without a `script`, no model is chosen for new sessions. */
export async function startWorld(script?: readonly string[], others: readonly string[] = []): Promise<World> {
	const server = await testServer({ plugins: [TEST_MODEL_PROVIDER, await installed(), ...others] }, context);
	const world = worldOn(server, await newFolder());
	if (script !== undefined) await chooseModel(world, script);
	return world;
}

/** Makes a model with these answers the default for new sessions. Its provider is the answer. */
export async function chooseModel({ server, root }: World, script: readonly string[], name = "Claude") {
	const by = await owner(server, context);
	const pi = await root(piOf);
	const provider = await testModelProvider(server, { workspace: pi, by, script: [...script], name }, context);
	await root(async (ctx) => {
		const { list } = await ctx.get(ThingsList, { workspace: pi, kind: SessionDefaultsKind.name, from: "" });
		const { rows } = await until(list, ({ rows }) => rows.length > 0, within("the defaults", ctx));
		const thing = idOf(SessionDefaultsKind, rows[0]!)!;
		const defaults = await ctx.get(SessionDefaultsKind.contract, { workspace: pi, thing });
		const model = { provider, model: ids.model("faux-1"), thinking: "off" as const };
		await withTicks(defaults, "edit")!.setFields({ model }, ctx);
	});
	return provider;
}
