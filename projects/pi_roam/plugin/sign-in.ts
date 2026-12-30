// Signs in the owner once Auth0 has, so a browser needs no owner link.
//
// The login service (infra/app/login.yaml) names who logged in, in a header it never lets a browser set. The network
// policy lets nothing else reach this pod, so a request from another machine came through it. The agent's programs, and
// the containers it starts, share this machine: whatever they claim is refused.
import { readFileSync } from "node:fs";
import { networkInterfaces } from "node:os";
import { type Ctx, contribute, type FacetHost, type PiRoamPrincipal } from "@earendil-works/pi-roam/v1";
import { type HttpRequest, type HttpResponse, PageHeadScripts, People } from "@earendil-works/pi-roam/v1/server";
import { SignInFlow, SignInProviders } from "@earendil-works/pi-roam/v1/server/sign-in";
import { messages } from "./messages.ts";
import { tasksPlugin } from "./plugin.ts";
import { GO_SIGN_IN, PROVIDER, signInPage } from "./sign-in-page.ts";

const EMAIL_HEADER = "x-forwarded-email";
const NO_STORE = { "Cache-Control": "no-store" };
/** How an IPv4 address looks to a server that also listens on IPv6. */
const MAPPED = /^::ffff:/i;

export type SignInOptions = {
	/** Holds the owner's email. Without the file, this way of signing in is off. */
	readonly ownerFile: string;
	readonly ownAddresses: () => ReadonlySet<string>;
};

/** Every address of this machine, read each time because they can change. */
export function ownAddresses(): ReadonlySet<string> {
	return new Set(Object.values(networkInterfaces()).flatMap((list) => (list ?? []).map(({ address }) => address)));
}

function readOwner(file: string): string | undefined {
	try {
		return readFileSync(file, "utf8").trim().toLowerCase() || undefined;
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code === "ENOENT") return undefined;
		throw error;
	}
}

function isOwner(request: HttpRequest, email: string, own: ReadonlySet<string>): boolean {
	const from = request.remoteAddress?.replace(MAPPED, "");
	if (request.provenance.kind !== "remote" || from === undefined || own.has(from)) return false;
	return request.headers.get(EMAIL_HEADER)?.toLowerCase() === email;
}

async function signInOwner(ctx: Ctx): Promise<HttpResponse> {
	const { person, name } = await (await ctx.get(People, {})).owner({}, ctx);
	const flow = await ctx.get(SignInFlow, {});
	const identity = { provider: PROVIDER, subject: person };
	await flow.identify({ ...identity, person }, ctx);
	const done = await flow.complete({ ...identity, name, makes: "none", label: "Auth0", kind: "browser" }, ctx);
	if (done.kind !== "signed-in") return { kind: "error", status: 403 };
	return { kind: "json", value: { token: done.issued.token }, headers: NO_STORE };
}

export function serveSignIn(host: FacetHost<PiRoamPrincipal>, options: SignInOptions): void {
	const email = readOwner(options.ownerFile);
	if (email === undefined) return;
	contribute(host, tasksPlugin.id("sign-in"), (self) => {
		self.contribute(SignInProviders, {
			name: PROVIDER,
			title: messages.message("auth0"),
			routes: {
				"GET /": async ({ nonce }) => ({ kind: "html", body: signInPage(nonce), headers: NO_STORE }),
				"POST /": async (request, ctx) =>
					isOwner(request, email, options.ownAddresses()) ? signInOwner(ctx) : { kind: "error", status: 403 },
			},
		});
		self.contribute(PageHeadScripts, { source: GO_SIGN_IN, when: "signedOut" });
		return {};
	});
}
