// Opens what the version before wrote.
import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { it } from "node:test";
import {
	BACKGROUND_CONTEXT as context,
	createHost,
	defineFacet,
	type Facet,
	type Host,
	method,
	obj,
	openStore,
	type PiRoamPrincipal,
	Server,
	sqliteBackend,
	str,
	WorkspaceId,
} from "@earendil-works/pi-roam/v1";
import { callerKey, openNodeSqliteDatabase } from "@earendil-works/pi-roam/v1/server";
import { tasksPlugin } from "../plugin.ts";
import { SandboxStore, serveStore } from "../store.ts";

const Claim = { name: str(), session: WorkspaceId };
const OldStore = tasksPlugin.local("sandbox-store", {
	version: 1,
	params: {},
	members: { put: method(obj(Claim)) },
});
const OldClaims = tasksPlugin.table("sandbox-claims", { version: 1, columns: Claim, key: ["name"] });

it("keeps who has each sandbox, without a time", async () => {
	const path = join(await mkdtemp(join(tmpdir(), "store-")), "store.db");
	const claim = { name: "sandbox-0", session: "s1" as WorkspaceId };
	const before = defineFacet((host) => {
		host.serve(OldStore, (_params, self) => {
			const claims = self.table(OldClaims);
			const put = (row: typeof claim, ctx: typeof context) =>
				self.tx(async (tx) => {
					tx.put(claims, row);
					return null;
				}, ctx);
			return { put };
		});
	});
	await on(path, before, async (host) => void (await (await host.get(OldStore, {}, context)).put(claim, context)));

	await on(path, defineFacet(serveStore), async (host) => {
		const store = await host.get(SandboxStore, {}, context);
		const page = await store.claims.one.page({ name: "sandbox-0" }, 1, context);
		assert.deepEqual(page.items, [{ ...claim, since: 0 }]);
	});
});

async function on(path: string, facet: Facet<PiRoamPrincipal>, work: (host: Host<PiRoamPrincipal>) => Promise<void>) {
	const store = await openStore(sqliteBackend(await openNodeSqliteDatabase(path)), context);
	const principal = { kind: "server" } as const;
	const onError = (error: { readonly kind: string }) => assert.fail(error.kind);
	const host = createHost<PiRoamPrincipal>({
		address: Server(),
		principal,
		principalKey: callerKey,
		store,
		onError,
	});
	try {
		await host.load([{ name: "agent-tasks", facet }], context);
		await work(host);
	} finally {
		await host.close(context);
		await store.close(context);
	}
}
