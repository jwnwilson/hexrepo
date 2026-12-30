// What the page asks the server, and how it stays fresh.

const REFRESH_MS = 15_000;
const TIMEOUT_MS = 120_000; // Longer than the server waits for Notion
const NOT_REACHED = "The task board can't be reached. Try again.";
export const SIGNED_OUT = "signedOut";

export const problem = (error, message) => ({ error, message });

/** Resolves to {ok} or to {error, message}, and never throws. */
export async function ask(request) {
  try {
    const response = await fetch("/board-api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (response.status === 401) return problem(SIGNED_OUT, "You've been signed out.");
    if (response.ok) return await response.json();
  } catch {
    // Offline, too slow, or an answer that isn't JSON
  }
  return problem("unreachable", NOT_REACHED);
}

/**
 * Asks at once, every 15 seconds and when the tab shows again: never twice at a
 * time, and never for a hidden tab. `draw` gets the last good answer, its time and
 * what is wrong now. `loaded` hears of each good answer first. `start` is shown until
 * the first answer.
 */
export function keepFresh(load, draw, loaded, start = null) {
  let shown = { value: start, at: null, trouble: null };
  let underway = null;
  let changes = 0;
  let isStopped = false;

  const set = (next) => {
    if (isStopped) return;
    shown = next;
    draw(shown);
  };
  const show = (value) => {
    loaded(value);
    set({ value, at: new Date(), trouble: null });
  };
  const loadOnce = async () => {
    const before = changes;
    const answer = await load();
    // From before a change, or for a page that was left, so it could undo something newer
    if (isStopped || before !== changes) return;
    if ("ok" in answer) show(answer.ok);
    else set({ ...shown, trouble: answer });
  };
  const poll = () => {
    underway ??= loadOnce().finally(() => {
      underway = null;
    });
    return underway;
  };
  const tick = () => {
    if (!document.hidden) poll();
  };
  const timer = setInterval(tick, REFRESH_MS);
  document.addEventListener("visibilitychange", tick);
  tick();

  return {
    /** What a change answered. Newer than a request that is still on its way. */
    show(value) {
      changes += 1;
      show(value);
    },
    update: (edit) => set({ ...shown, value: edit(shown.value) }),
    draw: () => set(shown),
    async refresh() {
      await underway;
      if (!isStopped) await poll();
    },
    async change(run) {
      changes += 1;
      const answer = await run();
      changes += 1;
      return answer;
    },
    stop() {
      isStopped = true;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    },
  };
}
