import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdtemp, writeFile } from "node:fs/promises";
import { type IncomingMessage, request } from "node:http";
import { networkInterfaces, tmpdir } from "node:os";
import { join } from "node:path";
import { text } from "node:stream/consumers";
import { afterEach, it } from "node:test";
import { runInNewContext } from "node:vm";
import {
	BACKGROUND_CONTEXT as context,
	contribute,
	defineFacet,
	type FacetHost,
	type PiRoamPrincipal,
} from "@earendil-works/pi-roam/v1";
import { Http } from "@earendil-works/pi-roam/v1/server";
import { SignIns } from "@earendil-works/pi-roam/v1/server/sign-in";
import { owner, type TestServer, testServer } from "@earendil-works/pi-roam/v1/testing";
import { tasksPlugin } from "../plugin.ts";
import { deviceName, isThisMachine, serveSignIn } from "../sign-in.ts";
import { GO_SIGN_IN, SIGN_IN_PATH, signInPage } from "../sign-in-page.ts";

const HOST = "pi.example.com";
const OWNER = "me@example.com";

let server: TestServer;
afterEach(() => server?.close(context));

/** The test's own requests come from this machine, so `isHere` says whether they count as that. */
async function start(isHere: boolean, ownerFile?: string): Promise<void> {
	const file = join(await mkdtemp(join(tmpdir(), "sign-in-")), "OWNER_EMAIL");
	await writeFile(file, OWNER);
	const facet = defineFacet((host: FacetHost<PiRoamPrincipal>) => {
		contribute(host, tasksPlugin.id("test-host"), (self) => {
			self.contribute(Http, { hosts: [HOST] });
			return {};
		});
		serveSignIn(host, { ownerFile: ownerFile ?? file, isThisMachine: () => isHere });
	});
	server = await testServer({ facets: [{ name: "auth0-sign-in-test", facet }] }, context);
}

async function ask(method: string, path: string, headers: Record<string, string>) {
	const sent = request({ host: "127.0.0.1", port: server.port, method, path, headers: { host: HOST, ...headers } });
	sent.end();
	const [response] = (await once(sent, "response")) as [IncomingMessage];
	return { status: response.statusCode, body: await text(response) };
}

it("signs in the owner that the login names", async () => {
	await start(false);

	const { status, body } = await ask("POST", SIGN_IN_PATH, { "x-forwarded-email": "Me@Example.com" });

	assert.equal(status, 200);
	const { token } = JSON.parse(body) as { token: string };
	const signedIn = await server.host.root(async (ctx) => (await ctx.get(SignIns, {})).verify(token, ctx), context);
	assert.equal(signedIn?.kind === "person" && signedIn.person, (await owner(server, context)).person);
	assert.match((await ask("GET", "/", {})).body, /pi-roam\/sign-in\/auth0/);
});

it("refuses everyone else", async () => {
	await start(false);
	const attempts: Record<string, string>[] = [
		{},
		{ "x-forwarded-email": "" },
		{ "x-forwarded-email": "them@example.com" },
		{ "x-forwarded-email": `${OWNER}, them@example.com` },
		{ "x-forwarded-user": OWNER },
		{ "x-forwarded-email": OWNER, host: `127.0.0.1:${server.port}` },
	];
	for (const headers of attempts) {
		const { status, body } = await ask("POST", SIGN_IN_PATH, headers);
		assert.equal(status, 403, JSON.stringify(headers));
		assert.doesNotMatch(body, /token/);
	}
});

it("refuses requests from its own machine, where the agent's programs run", async () => {
	await start(true);

	assert.equal((await ask("POST", SIGN_IN_PATH, { "x-forwarded-email": OWNER })).status, 403);
	const own = Object.values(networkInterfaces()).flatMap((list) => (list ?? []).map(({ address }) => address));
	for (const address of [...own, "127.0.0.2", "::1", "::ffff:127.0.0.1", undefined]) {
		assert.ok(isThisMachine(address), address);
	}
	assert.ok(!isThisMachine("::ffff:203.0.113.7"));
});

it("is off without an owner", async () => {
	await start(false, "/nowhere/OWNER_EMAIL");

	assert.equal((await ask("POST", SIGN_IN_PATH, { "x-forwarded-email": OWNER })).status, 404);
	assert.doesNotMatch((await ask("GET", "/", {})).body, /pi-roam\/sign-in\/auth0/);
});

/** Runs a page's script as a browser at `address` would. */
async function run(script: string, address: string, answer: { status: number; body: unknown }, stored = {}) {
	const went: string[] = [];
	const kept = new Map<string, string>(Object.entries(stored));
	const storage = {
		getItem: (key: string) => kept.get(key) ?? null,
		setItem: (key: string, value: string) => kept.set(key, String(value)),
		removeItem: (key: string) => kept.delete(key),
	};
	const { origin, pathname, search, hash } = new URL(address);
	const status = { textContent: "" };
	const window = {};
	runInNewContext(script, {
		location: { origin, pathname, search, hash, replace: (to: string) => went.push(to) },
		document: { getElementById: () => status },
		fetch: async () => new Response(JSON.stringify(answer.body), { status: answer.status }),
		localStorage: storage,
		sessionStorage: storage,
		self: window,
		top: window,
		URL,
		Date,
	});
	await new Promise((resolve) => setTimeout(resolve, 20));
	return { went, kept, said: status.textContent };
}

const scriptOf = (page: string) => /<script nonce="n">([\s\S]*)<\/script>/.exec(page)![1]!;

it("returns to the page that was asked for, on this site only", async () => {
	const signedIn = { status: 200, body: { token: "t" } };
	const asked = await run(GO_SIGN_IN, `https://${HOST}/at/w/1?app=a%26b#c`, signedIn);
	assert.equal(asked.went.length, 1);

	const back = await run(scriptOf(signInPage("n")), `https://${HOST}${asked.went[0]}`, signedIn);
	assert.deepEqual(back.went, [`https://${HOST}/at/w/1?app=a%26b#c`]);
	assert.equal(back.kept.get("pi.sign-in"), "t");

	// Another site can send a browser here, so one that is signed in keeps its sign-in
	const kept = await run(scriptOf(signInPage("n")), `https://${HOST}${asked.went[0]}`, signedIn, {
		"pi.sign-in": "old",
	});
	assert.deepEqual([kept.went, kept.kept.get("pi.sign-in")], [back.went, "old"]);

	for (const elsewhere of [
		"",
		"https://evil.example/",
		"//evil.example/",
		"/\\evil.example/",
		"javascript:alert(1)",
		"%",
	]) {
		const { went } = await run(
			scriptOf(signInPage("n")),
			`https://${HOST}${SIGN_IN_PATH}#${elsewhere === "%" ? "%" : encodeURIComponent(elsewhere)}`,
			signedIn,
		);
		assert.deepEqual(went, [`https://${HOST}/`], elsewhere);
	}
});

it("ends the Auth0 login too when someone signs out", async () => {
	const signedIn = { status: 200, body: { token: "t" } };
	// What Pi Roam leaves in a tab whose sign-in has ended
	const left = { "pi-roam.page-sign-in": "id.secret" };

	const out = await run(GO_SIGN_IN, `https://${HOST}/at/w/1`, signedIn, left);
	assert.deepEqual(out.went, ["/oauth2/sign_out"]);

	const next = await run(GO_SIGN_IN, `https://${HOST}/`, signedIn, Object.fromEntries(out.kept));
	assert.match(next.went[0] ?? "", /^\/_pi-roam\/sign-in\/auth0\//);
	assert.ok(![...out.kept.values()].some((value) => value.includes("secret")));

	// Another tab with the same sign-in, reloaded at the same moment, and after logging in again
	const kept = Object.fromEntries(out.kept);
	const atOnce = await run(GO_SIGN_IN, `https://${HOST}/`, signedIn, { ...kept, ...left });
	assert.deepEqual(atOnce.went, ["/oauth2/sign_out"]);
	const earlier = { "hexrepo.logged-out": `id ${Date.now() - 60_000}` };
	const later = await run(GO_SIGN_IN, `https://${HOST}/`, signedIn, { ...earlier, ...left });
	assert.match(later.went[0] ?? "", /^\/_pi-roam\/sign-in\/auth0\//);
});

it("says so when it is refused, and doesn't try for ever", async () => {
	const refusal = { status: 403, body: {} };
	const page = await run(scriptOf(signInPage("n")), `https://${HOST}${SIGN_IN_PATH}`, refusal);
	assert.deepEqual(page.went, []);
	assert.match(page.said, /owner/);

	const first = await run(GO_SIGN_IN, `https://${HOST}/`, refusal);
	const again = await run(GO_SIGN_IN, `https://${HOST}/`, refusal, Object.fromEntries(first.kept));
	assert.deepEqual([first.went.length, again.went.length], [1, 0]);
});

it("tells devices apart in the list of sign-ins", () => {
	assert.equal(deviceName("Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) Safari/604.1"), "iPhone");
	assert.equal(deviceName("Mozilla/5.0 (Linux; Android 16; Pixel 9) Chrome/161.0.0.0"), "Android");
	assert.equal(deviceName(null), "Browser");
});
