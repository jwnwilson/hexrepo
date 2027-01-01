// When a sandbox is in use, when it may be cleaned, and when it is free again. Only rules: `sandboxes.ts` asks them.

export type SandboxState = "free" | "in_use" | "cleaning" | "unreachable";
/** `sessions` are those that use the sandbox now. `isClean` is what `clean --check` said, if `needsCheck` asked for it. */
export type Seen = {
	readonly sessions: readonly string[];
	readonly isReachable: boolean;
	readonly isClean?: boolean;
};
export type Remembered = {
	/** Whether a job's files may be there. */
	readonly isDirty: boolean;
	/** When its last session was found gone, or, once it is clean, when the cleaning ended. */
	readonly quietSince: number | null;
	/** Until it is cleaned, has restarted and was checked. */
	readonly isCleaning: boolean;
};
export type Next = { readonly state: SandboxState; readonly remember: Remembered; readonly shouldClean: boolean };

/** How long an archived session can be restored and still find its files. */
export const QUIET_MS = 600_000;
/** A cleaned sandbox restarts, and its old SSH server still answers for the first seconds. */
export const RESTART_MS = 20_000;

/** What is remembered of a sandbox that was never used. */
export const NEW: Remembered = { isDirty: false, quietSince: null, isCleaning: false };
const USED: Remembered = { isDirty: true, quietSince: null, isCleaning: false };

/** What to remember after `clean` worked. The sandbox isn't clean yet: it finishes that while it restarts. */
export function cleaned(now: number): Remembered {
	return { isDirty: false, quietSince: now, isCleaning: true };
}

/**
 * What is remembered of a sandbox that a session claimed. So it is cleaned even if that session came and went between
 * two looks.
 */
export function claimed(remembered: Remembered): Remembered {
	return remembered.isCleaning ? remembered : { ...remembered, isDirty: true };
}

/** What is remembered of a free sandbox that is about to restart. Nobody gets it until it has. */
export const held = cleaned;

/** What is remembered of a sandbox that the owner took from its session: it is cleaned at once. */
export const TAKEN: Remembered = { isDirty: true, quietSince: null, isCleaning: true };

/** Whether it is only kept until it has restarted. Nothing in it is left to clean. */
export function isRestarting({ isDirty, isCleaning }: Remembered): boolean {
	return !isDirty && isCleaning;
}

/** Whether it was cleaned and had time to restart, so that only `clean --check` can say whether it is free. */
export function needsCheck(remembered: Remembered, now: number): boolean {
	return isRestarting(remembered) && now - (remembered.quietSince ?? now) >= RESTART_MS;
}

export function next(seen: Seen, remembered: Remembered, now: number): Next {
	const { isReachable } = seen;
	// Remembered even if it can't be reached, because the job's files will be there when it is back
	if (seen.sessions.length > 0) return stay(isReachable ? "in_use" : "unreachable", USED);
	if (isRestarting(remembered)) return restarted(seen, remembered, now);
	if (!isReachable) return stay("unreachable", remembered);
	if (!remembered.isDirty) return stay("free", remembered);
	const quietSince = remembered.quietSince ?? now;
	const isDue = remembered.isCleaning || now - quietSince >= QUIET_MS;
	if (!isDue) return stay("in_use", { ...remembered, quietSince });
	return { state: "cleaning", remember: { ...remembered, quietSince, isCleaning: true }, shouldClean: true };
}

function restarted({ isReachable, isClean }: Seen, remembered: Remembered, now: number): Next {
	if (!isReachable || isClean === undefined || !needsCheck(remembered, now)) return stay("cleaning", remembered);
	if (isClean) return stay("free", NEW);
	return { state: "cleaning", remember: { ...remembered, isDirty: true }, shouldClean: true };
}

function stay(state: SandboxState, remember: Remembered): Next {
	return { state, remember, shouldClean: false };
}
