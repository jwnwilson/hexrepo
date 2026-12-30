// What a browser runs to sign in: plain scripts, because no plugin runs on a page that is signed out.
import { SIGN_IN_STORAGE } from "@earendil-works/pi-roam/v1";

export const PROVIDER = "auth0";
export const SIGN_IN_PATH = `/_pi-roam/sign-in/${PROVIDER}/`;

/** If a new sign-in doesn't work, the page stays signed out instead of going round for ever. */
const RETRY_AFTER_MS = 10_000;
const REFUSED = "You're logged in, but not as this Pi's owner. Ask the owner for an invite, or run make login-link.";
const FAILED = "Signing in didn't work. Reload the page to try again.";

/** On a signed-out page: goes to the sign-in page, which returns here. */
export const GO_SIGN_IN = `(() => {
	if (self !== top) return;
	const key = "hexrepo.sign-in-tried";
	if (Date.now() - Number(sessionStorage.getItem(key)) < ${RETRY_AFTER_MS}) return;
	sessionStorage.setItem(key, String(Date.now()));
	location.replace("${SIGN_IN_PATH}#" + encodeURIComponent(location.pathname + location.search + location.hash));
})();`;

const SIGN_IN = `(async () => {
	const key = ${JSON.stringify(SIGN_IN_STORAGE)};
	const back = () => {
		try {
			const url = new URL(decodeURIComponent(location.hash.slice(1)), location.origin);
			if (url.origin === location.origin) return url.href;
		} catch {}
		return location.origin + "/";
	};
	const say = (text) => { document.getElementById("status").textContent = text; };
	// Pi Roam's page forgets a sign-in that has ended before it comes here
	if (localStorage.getItem(key)) return location.replace(back());
	try {
		const answer = await fetch("${SIGN_IN_PATH}", { method: "POST" });
		if (answer.status === 403) return say(${JSON.stringify(REFUSED)});
		const { token } = await answer.json();
		if (typeof token !== "string") throw new Error("no token");
		localStorage.setItem(key, token);
		location.replace(back());
	} catch { say(${JSON.stringify(FAILED)}); }
})();`;

export function signInPage(nonce: string): string {
	return `<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Pi Roam</title>
<p id="status" role="status">Signing in…</p>
<script nonce="${nonce}">${SIGN_IN}</script>`;
}
