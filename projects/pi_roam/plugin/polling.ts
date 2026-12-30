// Keeps an answer of the server fresh while someone looks at it.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Problem } from "./contract.ts";

export const REFRESH_MS = 15_000;

export type Outcome<T> = { readonly ok: T } | Problem;

type Shown<T> = {
	/** The last good answer, also after a failure. */
	readonly value: T | null;
	readonly at: Date | null;
	readonly problem: Problem | null;
};

export type Polled<T> = Shown<T> & {
	show(value: T): void;
	/** Runs a change, so that an answer from before it is never shown after it. */
	change<R>(run: () => Promise<R>): Promise<R>;
	refresh(): Promise<void>;
};

/** Asks at once, every `everyMs` and when the tab shows again: never twice at a time, and never for a hidden tab. */
export function usePolled<T>(ask: () => Promise<Outcome<T>>, everyMs: number): Polled<T> {
	const [shown, setShown] = useState<Shown<T>>({ value: null, at: null, problem: null });
	const latest = useRef(ask);
	useLayoutEffect(() => {
		latest.current = ask;
	});
	const out = useRef<Promise<void> | null>(null);
	const changes = useRef(0);

	const show = useCallback((value: T) => setShown({ value, at: new Date(), problem: null }), []);
	const poll = useCallback(() => {
		const load = async () => {
			const before = changes.current;
			const outcome = await latest.current();
			if (before !== changes.current) return;
			if ("ok" in outcome) show(outcome.ok);
			else setShown((last) => ({ ...last, problem: outcome }));
		};
		out.current ??= load().finally(() => {
			out.current = null;
		});
		return out.current;
	}, [show]);
	const refresh = useCallback(async () => {
		// One under way may have asked before the change
		await out.current;
		await poll();
	}, [poll]);
	const change = useCallback(async <R>(run: () => Promise<R>) => {
		changes.current += 1;
		try {
			return await run();
		} finally {
			changes.current += 1;
		}
	}, []);

	useEffect(() => {
		const tick = () => {
			if (!document.hidden) void poll();
		};
		tick();
		const timer = setInterval(tick, everyMs);
		document.addEventListener("visibilitychange", tick);
		return () => {
			clearInterval(timer);
			document.removeEventListener("visibilitychange", tick);
		};
	}, [poll, everyMs]);

	return { ...shown, show, change, refresh };
}
