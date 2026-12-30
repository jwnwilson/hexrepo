// Signs in the owner once Auth0 has, so a browser needs no owner link.
//
// The login service (infra/app/login.yaml) names who logged in, in a header it never lets a browser set. The network
// policy lets no other pod reach this one, so a request from another machine came through it. What comes from this pod
// is refused: the containers that the agent starts could claim to be anyone.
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
/** In this order: a phone also names the system that it is based on. */
const DEVICES = ["iPhone", "iPad", "Android", "Macintosh", "Windows", "Linux"];

export type SignInOptions = {
	/** Holds the owner's email. Without the file, this way of signing in is off. */
	readonly ownerFile: string;
	readonly isThisMachine: (address: string | undefined) => boolean;
};

/** Whether a request came from this pod, its loopback and Docker containers included, or from nowhere known. */
export function isThisMachine(address: string | undefined): boolean {
	const from = address?.replace(MAPPED, "");
	if (from === undefined || from === "::1" || from.startsWith("127.")) return true;
	// Read each time, because they can change
	return Object.values(networkInterfaces()).some((list) => list?.some((own) => own.address === from));
}

/** What the list of sign-ins calls a browser, so that its owner knows which one to end. */
export function deviceName(userAgent: string | null): string {
	return DEVICES.find((name) => userAgent?.includes(name)) ?? "Browser";
}

function readOwner(file: string): string | undefined {
	try {
		return readFileSync(file, "utf8").trim().toLowerCase() || undefined;
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code === "ENOENT") return undefined;
		throw error;
	}
}

function isOwner(request: HttpRequest, email: string, isHere: boolean): boolean {
	if (request.provenance.kind !== "remote" || isHere) return false;
	return request.headers.get(EMAIL_HEADER)?.toLowerCase() === email;
}

async function signInOwner(request: HttpRequest, ctx: Ctx): Promise<HttpResponse> {
	const { person, name } = await (await ctx.get(People, {})).owner({}, ctx);
	const flow = await ctx.get(SignInFlow, {});
	const identity = { provider: PROVIDER, subject: person };
	await flow.identify({ ...identity, person }, ctx);
	const label = deviceName(request.headers.get("user-agent"));
	const done = await flow.complete({ ...identity, name, makes: "none", label, kind: "browser" }, ctx);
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
					isOwner(request, email, options.isThisMachine(request.remoteAddress))
						? signInOwner(request, ctx)
						: { kind: "error", status: 403 },
			},
		});
		self.contribute(PageHeadScripts, { source: GO_SIGN_IN, when: "signedOut" });
		return {};
	});
}
