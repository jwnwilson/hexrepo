// Runs inside OpenHands' page, as one file because OpenHands loads only one.
// It relies on three places in the page: the message box, the agent's messages
// and the sidebar's settings link.
// The rest goes through OpenHands' App features. "make check-canvas" looks for both.

const MAX_SUGGESTIONS = 3;
const MAX_LENGTH = 120;
const CONTEXT_LINES = 3;
// Beyond this many edits, a whole part is shown as replaced
const MAX_EDITS = 1500;
const SUGGESTIONS = /<!-- suggestions: ((?:(?!-->).)*) -->\s*$/;

/** The replies Claude hid at the end of a message, or none if any is wrong. */
export function parseSuggestions(text) {
  const found = SUGGESTIONS.exec(text);
  if (!found) return [];
  let list;
  try {
    list = JSON.parse(found[1]);
  } catch {
    return [];
  }
  if (!Array.isArray(list) || list.length > MAX_SUGGESTIONS) return [];
  if (!list.every((item) => typeof item === "string")) return [];
  const trimmed = list.map((item) => item.trim());
  const isValid = trimmed.every((item) => item && item.length <= MAX_LENGTH);
  return isValid ? trimmed : [];
}

/** Where an image is inside the workspace, or null if it is anywhere else. */
export function workspacePath(src, workingDir) {
  if (!src || src.startsWith("//") || /^[a-z][a-z0-9+.-]*:/i.test(src)) return null;
  let path;
  try {
    path = decodeURIComponent(src);
  } catch {
    return null;
  }
  const root = `${workingDir.replace(/\/+$/, "")}/`;
  if (path.startsWith("/")) {
    if (!path.startsWith(root)) return null;
    path = path.slice(root.length);
  }
  const parts = [];
  for (const part of path.split("/")) {
    if (part === "..") {
      if (parts.length === 0) return null;
      parts.pop();
    } else if (part && part !== ".") {
      parts.push(part);
    }
  }
  return parts.join("/") || null;
}

export function imageUrl(conversationId, path) {
  const encoded = path.split("/").map(encodeURIComponent).join("/");
  return `/api/conversations/${encodeURIComponent(conversationId)}/workspace/${encoded}`;
}

export function conversationIdFrom(pathname) {
  const found = /^(?!.*\/shared\/).*\/conversations\/([0-9a-f-]+)(?:\/|$)/i.exec(pathname);
  return found ? found[1] : null;
}

/**
 * The fewest edits that turn one list of lines into another, as rows without
 * numbers, or null if they are too different to work out quickly. This is
 * Myers' algorithm, which Git uses too: each round allows one more edit, and
 * keeps how far each diagonal got. `trace` has those for the walk back.
 */
function editScript(before, after) {
  const most = Math.min(before.length + after.length, MAX_EDITS);
  const middle = most + 1;
  const reached = new Int32Array(2 * most + 3);
  const trace = [];
  const isInsert = (from, at, diagonal, edits) =>
    diagonal === -edits || (diagonal !== edits && from[at - 1] < from[at + 1]);

  const walkBack = () => {
    const rows = [];
    let x = before.length;
    let y = after.length;
    for (let edits = trace.length - 1; edits >= 0; edits--) {
      const from = trace[edits];
      const diagonal = x - y;
      const at = diagonal + edits + 1;
      const isAdded = isInsert(from, at, diagonal, edits);
      const lastX = edits === 0 ? 0 : isAdded ? from[at + 1] : from[at - 1];
      const lastY = edits === 0 ? 0 : lastX - (isAdded ? diagonal + 1 : diagonal - 1);
      while (x > lastX && y > lastY) {
        x -= 1;
        y -= 1;
        rows.push({ kind: "same", text: after[y] });
      }
      if (edits === 0) break;
      rows.push(isAdded ? { kind: "added", text: after[lastY] } : { kind: "removed", text: before[lastX] });
      x = lastX;
      y = lastY;
    }
    return rows.reverse();
  };

  for (let edits = 0; edits <= most; edits++) {
    trace.push(reached.slice(middle - edits - 1, middle + edits + 2));
    for (let diagonal = -edits; diagonal <= edits; diagonal += 2) {
      const at = middle + diagonal;
      let x = isInsert(reached, at, diagonal, edits) ? reached[at + 1] : reached[at - 1] + 1;
      while (x < before.length && x - diagonal < after.length && before[x] === after[x - diagonal]) x += 1;
      reached[at] = x;
      if (x >= before.length && x - diagonal >= after.length) return walkBack();
    }
  }
  return null;
}

const linesOf = (text) => (text ? text.split("\n") : []);
const rowsOf = (kind, lines) => lines.map((text) => ({ kind, text }));

/** Every line of both versions of a file, marked same, added or removed. */
export function compareLines(beforeText, afterText) {
  const before = linesOf(beforeText);
  const after = linesOf(afterText);
  const shortest = Math.min(before.length, after.length);
  let start = 0;
  while (start < shortest && before[start] === after[start]) start += 1;
  let end = 0;
  while (end < shortest - start && before.at(-1 - end) === after.at(-1 - end)) end += 1;

  const oldPart = before.slice(start, before.length - end);
  const newPart = after.slice(start, after.length - end);
  const rows = [
    ...rowsOf("same", after.slice(0, start)),
    ...(editScript(oldPart, newPart) ?? [...rowsOf("removed", oldPart), ...rowsOf("added", newPart)]),
    ...rowsOf("same", after.slice(after.length - end)),
  ];
  let oldNumber = 0;
  let newNumber = 0;
  return rows.map((row) => {
    if (row.kind !== "added") oldNumber += 1;
    if (row.kind !== "removed") newNumber += 1;
    return { ...row, number: row.kind === "removed" ? oldNumber : newNumber };
  });
}

/** Splits rows into parts, folding those away from any change. */
export function foldUnchanged(rows) {
  const isNear = new Uint8Array(rows.length);
  rows.forEach(({ kind }, index) => {
    if (kind !== "same") isNear.fill(1, Math.max(0, index - CONTEXT_LINES), index + CONTEXT_LINES + 1);
  });
  const parts = [];
  for (let start = 0, end; start < rows.length; start = end) {
    end = start + 1;
    while (end < rows.length && isNear[end] === isNear[start]) end += 1;
    // Folding one line would save no space
    const isFolded = !isNear[start] && end - start > 1;
    const part = rows.slice(start, end);
    const isJoined = !isFolded && parts.at(-1)?.isFolded === false;
    parts.push({ isFolded, rows: isJoined ? parts.pop().rows.concat(part) : part });
  }
  return parts;
}

const NAME = "chat-extras";
const CHAT_BOX = '[data-testid="interactive-chat-box"]';
// In the open sidebar and the phone's menu, and in the narrow sidebar
const SETTINGS_LINKS =
  '[data-testid="backend-selector-settings-link"], [data-testid="collapsed-settings-link"]';
const LOG_OUT = '[data-chat-extras="log-out"]';
// Belongs to the login in front of OpenHands
const LOG_OUT_PATH = "/oauth2/sign_out";
const LOG_OUT_ICON = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4
  M16 17l5-5-5-5M21 12H9"/></svg>`;
const AGENT_MESSAGE = '[data-testid="agent-message"]';
const PICTURE = 'img[data-chat-extras="picture"]';
const SMALLEST_ENLARGEMENT = 2;
// Keeps a very large change from slowing the page or the server down
const MAX_COUNTED_FILES = 200;
const MAX_ROWS = 1000;
const REQUESTS_AT_ONCE = 6;
const READ_FAILED = "Couldn't read the changes. Try again.";
const CANNOT_SHOW = "This file can't be shown. It may not be text, or be too large.";
const NO_TEXT = "This file is empty, or not text.";
const NO_LINES = "No lines changed.";
const SEND_FAILED = "Couldn't send. Try again.";
const STYLES = `
[data-chat-extras="replies"] { display: flex; flex-wrap: wrap; gap: 8px; }
${CHAT_BOX} > [data-chat-extras="replies"] { padding: 8px 0; }
[data-chat-extras="panel"] { padding: 16px; color: var(--oh-muted, #a3b0c4); font-size: 14px; }
[data-chat-extras="replies"] button {
  max-width: 100%; padding: 6px 12px; border-radius: 8px; cursor: pointer;
  border: 1px solid var(--oh-border, #3a4152); background: var(--oh-surface-raised, #2c313f);
  color: var(--oh-foreground, #eef2f7); font: inherit; font-size: 14px; text-align: left;
  overflow-wrap: anywhere;
}
[data-chat-extras="replies"] button:hover { background: var(--oh-interactive-hover, #363c4c); }
[data-chat-extras="replies"] button:focus-visible { outline: 2px solid var(--oh-focus, #8ab4f8); }
[data-chat-extras="replies"] button:disabled { cursor: not-allowed; opacity: 0.6; }
[data-chat-extras="replies"] [role="alert"] {
  flex-basis: 100%; margin: 0; color: var(--oh-danger, #ff8080); font-size: 14px;
}
${AGENT_MESSAGE} img[data-chat-extras="picture"] { cursor: zoom-in; }
${AGENT_MESSAGE} img[data-chat-extras="picture"]:focus-visible { outline: 2px solid var(--oh-focus, #8ab4f8); }
[data-chat-extras="viewer"] {
  width: 100vw; height: 100dvh; max-width: none; max-height: none; margin: 0; padding: 24px;
  border: 0; background: rgb(0 0 0 / 80%); cursor: zoom-out;
}
[data-chat-extras="viewer"][open] { display: flex; align-items: center; justify-content: center; }
[data-chat-extras="viewer"]::backdrop { background: none; }
[data-chat-extras="viewer"] img { max-width: 100%; max-height: 100%; object-fit: contain; cursor: default; }
[data-chat-extras="viewer"] button {
  position: absolute; top: 16px; right: 16px; width: 40px; height: 40px; border-radius: 8px;
  border: 1px solid #fff; background: #000; color: #fff; font-size: 20px; line-height: 1; cursor: pointer;
}
[data-chat-extras="viewer"] button:focus-visible { outline: 2px solid var(--oh-focus, #8ab4f8); }
[data-chat-extras="changes"] { color: var(--oh-foreground, #eef2f7); font-size: 14px; }
[data-chat-extras="changes"] header { display: flex; align-items: center; gap: 12px; padding: 12px 16px; }
[data-chat-extras="changes"] header strong { flex: 1; font-weight: 500; }
[data-chat-extras="changes"] p { margin: 0; padding: 12px 16px; color: var(--oh-muted, #a3b0c4); }
[data-chat-extras="changes"] p[role="alert"] { color: var(--oh-danger, #ff8080); }
[data-chat-extras="changes"] button {
  border: 0; background: none; color: inherit; font: inherit; text-align: left; cursor: pointer;
}
[data-chat-extras="changes"] button:hover { background: var(--oh-interactive-hover, #363c4c); }
[data-chat-extras="changes"] button:focus-visible { outline: 2px solid var(--oh-focus, #8ab4f8); outline-offset: -2px; }
[data-chat-extras="changes"] header button { padding: 2px 8px; border-radius: 6px; font-size: 18px; }
[data-chat-extras="file"] { border-top: 1px solid var(--oh-border, #3a4152); }
[data-chat-extras="file"] > button { display: flex; gap: 12px; width: 100%; padding: 10px 16px; }
[data-chat-extras="file"] > button::before { content: "›"; width: 8px; color: var(--oh-muted, #a3b0c4); }
[data-chat-extras="file"] > button[aria-expanded="true"]::before { transform: rotate(90deg); }
[data-chat-extras="file"] [data-part="name"] { flex: 1; min-width: 0; overflow-wrap: anywhere; }
[data-chat-extras="changes"] [data-part="counts"] { display: flex; gap: 8px; font-variant-numeric: tabular-nums; }
[data-part="counts"] [data-kind="added"] { color: var(--oh-success, #6fd08c); }
[data-part="counts"] [data-kind="removed"] { color: var(--oh-danger, #ff8080); }
[data-chat-extras="file"] [data-part="code"] {
  padding-bottom: 8px; font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12px; line-height: 20px;
}
[data-chat-extras="file"] [data-part="code"][hidden] { display: none; }
[data-part="code"] > div { display: grid; grid-template-columns: 48px 20px minmax(0, 1fr); padding-right: 16px; }
[data-part="code"] > div > :first-child { color: var(--oh-muted, #a3b0c4); text-align: right; padding-right: 8px; user-select: none; }
[data-part="code"] > div > :nth-child(2) { text-align: center; user-select: none; }
[data-part="code"] > div > :last-child { white-space: pre-wrap; overflow-wrap: anywhere; }
[data-part="code"] > [data-kind="added"] { background: rgb(60 180 90 / 18%); }
[data-part="code"] > [data-kind="removed"] { background: rgb(230 80 80 / 18%); }
${LOG_OUT} {
  display: inline-flex; flex: none; align-items: center; justify-content: center; width: 36px; height: 36px;
  border-radius: 6px; color: var(--oh-muted, #a3b0c4);
}
${LOG_OUT}:hover { background: var(--oh-surface-raised, #2c313f); color: var(--oh-foreground, #eef2f7); }
${LOG_OUT}:focus-visible { outline: 2px solid var(--oh-focus, #8ab4f8); }
[data-part="code"] > button { display: block; width: 100%; padding: 2px 16px 2px 68px; color: var(--oh-muted, #a3b0c4); }`;

/** Puts Log out beside each settings link. OpenHands redraws them, so this runs again. */
function placeLogOut() {
  document.querySelectorAll(LOG_OUT).forEach((link) => {
    if (!link.previousElementSibling?.matches(SETTINGS_LINKS)) link.remove();
  });
  document.querySelectorAll(SETTINGS_LINKS).forEach((settings) => {
    if (settings.nextElementSibling?.matches(LOG_OUT)) return;
    const link = element("a", { href: LOG_OUT_PATH, title: "Log out", innerHTML: LOG_OUT_ICON });
    link.dataset.chatExtras = "log-out";
    link.setAttribute("aria-label", "Log out");
    settings.after(link);
  });
}

const report = (message, error) => console.error(`${NAME}: ${message}`, error);

function element(tag, properties = {}, ...children) {
  const created = Object.assign(document.createElement(tag), properties);
  created.append(...children);
  return created;
}

/** Follows one conversation, and knows which replies to offer in it. */
function followReplies(host, id, onChange, onFinish) {
  let state = { suggestions: [], status: null, isSending: false, error: null };
  let isStopped = false;
  // Changes with everything the agent or user does. Starts from the time, so
  // that it also differs after a reload.
  let version = Date.now();
  const update = (changes) => {
    state = { ...state, ...changes };
    if (!isStopped) onChange();
  };

  const onItem = (item) => {
    version += 1;
    if (item.type === "status") {
      const isFinished = item.status !== state.status && item.status !== "running";
      update({ status: item.status });
      if (isFinished && !isStopped) onFinish();
    } else if (item.type === "message") {
      const suggestions = item.role === "agent" ? parseSuggestions(item.text) : [];
      update({ suggestions, error: null });
    }
  };

  const send = async (text) => {
    if (state.isSending) return;
    update({ isSending: true, error: null });
    const offered = state.suggestions;
    try {
      await host.conversation.send(id, text);
      // The answer may already be here, with replies of its own
      const isAnswered = state.suggestions !== offered;
      update({ isSending: false, ...(isAnswered ? {} : { suggestions: [] }) });
    } catch (error) {
      report("could not send a reply", error);
      update({ isSending: false, error: SEND_FAILED });
    }
  };

  let stopWatching = () => {};
  try {
    stopWatching = host.conversation.watch(id, onItem);
  } catch (error) {
    report("could not follow the conversation", error);
  }
  return {
    id,
    version: () => version,
    offered: () => (state.status === "idle" ? state : { ...state, suggestions: [] }),
    send,
    stop() {
      isStopped = true;
      stopWatching();
    },
  };
}

const mayNeedWorkspace = (src) => !/^([a-z][a-z0-9+.-]*:|\/\/|\/api\/|$)/i.test(src);

/**
 * Points images in one conversation's agent messages at its workspace.
 *
 * The version is part of the address. Without it, the browser would show the
 * old picture again after the agent replaced a file.
 */
function followImages(host, id, getVersion, onReady) {
  let workingDir = null;
  let isAsking = false;
  let isStopped = false;
  // After a failure, wait for another message before asking again
  let failedAt = null;
  let isRenewing = false;
  const waiting = new Set();
  const retried = new WeakSet();

  // Sets the cookie that lets the page load files from a workspace
  const openWorkspace = () =>
    host.agentServer.request({ method: "POST", path: "/api/auth/workspace-session" });

  const ask = async (messageCount) => {
    isAsking = true;
    try {
      const { workspace } = await host.agentServer.request({ path: `/api/conversations/${id}` });
      await openWorkspace();
      workingDir = workspace.working_dir;
    } catch (error) {
      failedAt = messageCount;
      report("could not open the workspace for images", error);
    }
    isAsking = false;
    // Checks the open conversation first, which may have changed by now
    if (!isStopped) onReady();
  };

  const sync = () => {
    if (isStopped || isAsking) return;
    if (waiting.size > 0 && countMessages() !== failedAt) renew();
    const images = [...document.querySelectorAll(`${AGENT_MESSAGE} img`)]
      .map((image) => ({ image, src: image.getAttribute("src") ?? "" }))
      .filter(({ src }) => mayNeedWorkspace(src));
    if (images.length === 0) return;
    if (workingDir === null) {
      const messageCount = countMessages();
      if (messageCount !== failedAt) ask(messageCount);
      return;
    }
    for (const { image, src } of images) {
      const path = workspacePath(src, workingDir);
      if (path) image.setAttribute("src", `${imageUrl(id, path)}?v=${getVersion()}`);
    }
  };

  const isShown = (src) => src.startsWith(imageUrl(id, ""));
  const countMessages = () => document.querySelectorAll(AGENT_MESSAGE).length;

  // OpenHands forgets who may load images when it restarts. Each image gets
  // one more try, so that a missing file can't cause a loop.
  const renew = async () => {
    if (isRenewing) return;
    isRenewing = true;
    const messageCount = countMessages();
    try {
      await openWorkspace();
      if (!isStopped) retryWaiting();
    } catch (error) {
      failedAt = messageCount;
      report("could not open the workspace for images again", error);
    }
    isRenewing = false;
  };

  const retryWaiting = () => {
    const images = [...waiting];
    waiting.clear();
    for (const image of images) {
      // The page may have redrawn it. Then sync changes the address instead.
      const src = image.getAttribute("src") ?? "";
      if (!isShown(src)) continue;
      retried.add(image);
      image.setAttribute("src", `${src}${src.includes("?") ? "&" : "?"}retry=1`);
    }
  };

  const onError = ({ target: image }) => {
    if (!image.matches?.(`${AGENT_MESSAGE} img`) || retried.has(image)) return;
    if (!isShown(image.getAttribute("src") ?? "")) return;
    waiting.add(image);
    renew();
  };
  // These events don't bubble, so this has to catch them on the way down
  document.addEventListener("error", onError, true);

  return {
    sync,
    stop() {
      isStopped = true;
      document.removeEventListener("error", onError, true);
    },
  };
}

/** Opens images in agent messages larger, by click or keyboard. */
function enlargeImages() {
  let viewer = null;

  const open = (image) => {
    const picture = element("img", { src: image.src, alt: image.alt });
    // Small images would otherwise open no larger than they already are
    const width = Math.max(image.naturalWidth, image.clientWidth * SMALLEST_ENLARGEMENT);
    if (width > 0) picture.style.width = `${width}px`;
    const close = element("button", { type: "button", textContent: "×", title: "Close" });
    close.setAttribute("aria-label", "Close");
    const opened = element("dialog", {}, picture, close);
    opened.dataset.chatExtras = "viewer";
    opened.setAttribute("aria-label", image.alt || "Image");
    opened.addEventListener("click", ({ target }) => target !== picture && opened.close());
    opened.addEventListener("close", () => {
      opened.remove();
      viewer = null;
    });
    document.body.append(opened);
    opened.showModal();
    viewer = opened;
  };

  const onClick = ({ target }) => target.matches?.(PICTURE) && open(target);
  const onKey = (event) => {
    if (!event.target.matches?.(PICTURE) || !["Enter", " "].includes(event.key)) return;
    event.preventDefault();
    open(event.target);
  };
  document.addEventListener("click", onClick);
  document.addEventListener("keydown", onKey);

  return {
    close: () => viewer?.close(),
    sync() {
      for (const image of document.querySelectorAll(`${AGENT_MESSAGE} img:not([data-chat-extras])`)) {
        if (image.closest("a, button")) continue;
        image.dataset.chatExtras = "picture";
        image.tabIndex = 0;
        image.setAttribute("role", "button");
      }
    },
    stop() {
      viewer?.close();
      document.removeEventListener("click", onClick);
      document.removeEventListener("keydown", onKey);
      for (const image of document.querySelectorAll(PICTURE)) {
        for (const name of ["data-chat-extras", "tabindex", "role"]) image.removeAttribute(name);
      }
    },
  };
}

const countOf = (rows, kind) => rows.filter((row) => row.kind === kind).length;
const plural = (count, noun) => `${count} ${noun}${count === 1 ? "" : "s"}`;
const SIGNS = { added: "+", removed: "−", same: "" };

function drawCounts({ added, removed }) {
  return Object.entries({ added, removed }).map(([kind, count]) => {
    const part = element("span", { textContent: `${SIGNS[kind]}${count}` });
    part.dataset.kind = kind;
    return part;
  });
}

function drawRow({ kind, number, text }) {
  const row = element("div", {}, ...[number, SIGNS[kind], text].map((part) => element("span", {}, `${part}`)));
  row.dataset.kind = kind;
  return row;
}

/** Rows, with a button in place of each folded part and of what is too long. */
function drawParts(items) {
  const drawMore = (label, hidden) => {
    const more = element("button", {
      type: "button",
      textContent: label,
      onclick: () => more.replaceWith(...drawParts(hidden)),
    });
    return more;
  };
  const rest = items.slice(MAX_ROWS);
  const restLines = rest.reduce((sum, item) => sum + (item.folded?.length ?? 1), 0);
  return [
    ...items
      .slice(0, MAX_ROWS)
      .map((item) =>
        item.folded ? drawMore(plural(item.folded.length, "unchanged line"), item.folded) : drawRow(item),
      ),
    ...(rest.length > 0 ? [drawMore(plural(restLines, "more line"), rest)] : []),
  ];
}

// OpenHands swaps bytes it can't read in the old version for U+FFFD, and
// answers with nothing for a new version that isn't text
const isText = (before, after) =>
  !`${before}${after}`.includes("\0") && !(after === "" && before.includes("\uFFFD"));

/** What to show for a file: its rows and their counts, or a note instead. */
function describeDiff(before, after) {
  if ((!before && !after) || !isText(before, after)) return { note: NO_TEXT };
  const rows = compareLines(before, after);
  const counts = { added: countOf(rows, "added"), removed: countOf(rows, "removed") };
  if (counts.added + counts.removed === 0) return { note: NO_LINES };
  const items = foldUnchanged(rows).flatMap((part) => (part.isFolded ? [{ folded: part.rows }] : part.rows));
  return { counts, items };
}

/** One file in the Changes tab, which starts closed. */
function createFile(path, read) {
  let shown = null;
  let isDrawn = false;
  const counts = element("span");
  const name = element("span", { textContent: path });
  const code = element("div", { hidden: true });
  const toggle = element("button", { type: "button" }, name, counts);
  const root = element("section", {}, toggle, code);
  counts.dataset.part = "counts";
  name.dataset.part = "name";
  code.dataset.part = "code";
  root.dataset.chatExtras = "file";
  toggle.setAttribute("aria-expanded", "false");

  // Long files take a while to draw, so this waits until one is open
  const drawCode = () => {
    if (code.hidden || isDrawn || !shown) return;
    isDrawn = true;
    code.replaceChildren(...(shown.note ? [element("p", { textContent: shown.note })] : drawParts(shown.items)));
  };
  toggle.onclick = () => {
    code.hidden = !code.hidden;
    toggle.setAttribute("aria-expanded", `${!code.hidden}`);
    if (!code.hidden && !shown) read(file);
    drawCode();
  };

  const file = {
    path,
    root,
    isRead: () => shown !== null,
    counts: () => shown?.counts ?? { added: 0, removed: 0 },
    show(next) {
      // Drawing it again would close the parts the user has opened
      if (shown?.key === next.key) return;
      shown = next;
      isDrawn = false;
      counts.replaceChildren(...(next.counts ? drawCounts(next.counts) : []));
      drawCode();
    },
  };
  return file;
}

/** Fills the Changes tab, and reads again when asked. */
function followChanges(host, id, container) {
  let workingDir = null;
  let files = null;
  let isReading = false;
  let isOutdated = false;
  let isStopped = false;
  // The newest request for each file, as answers can arrive in any order
  const newest = new WeakMap();

  const title = element("strong");
  const total = element("span");
  total.dataset.part = "counts";
  const refresh = element("button", { type: "button", textContent: "↻", title: "Refresh", onclick: () => read() });
  refresh.setAttribute("aria-label", "Refresh");
  const message = element("div");
  const list = element("div");
  const root = element("div", {}, element("header", {}, title, total, refresh), message, list);
  root.dataset.chatExtras = "changes";
  container.replaceChildren(root);

  const say = (text, isError = false) => {
    const note = text ? element("p", { textContent: text }) : null;
    if (isError) note.setAttribute("role", "alert");
    message.replaceChildren(...(note ? [note] : []));
  };

  const drawTotal = () => {
    // Part of a total would mislead
    const isComplete = files.length > 0 && files.every((file) => file.isRead());
    const sum = (kind) => files.reduce((all, file) => all + file.counts()[kind], 0);
    total.replaceChildren(...(isComplete ? drawCounts({ added: sum("added"), removed: sum("removed") }) : []));
  };

  const readFile = async (file) => {
    const request = {};
    newest.set(file, request);
    let next;
    try {
      const path = encodeURIComponent(`${workingDir.replace(/\/+$/, "")}/${file.path}`);
      const { original, modified } = await host.agentServer.request({ path: `/api/git/diff?path=${path}` });
      const key = JSON.stringify([original, modified]);
      next = { ...describeDiff(original ?? "", modified ?? ""), key };
    } catch (error) {
      report(`could not compare ${file.path}`, error);
      next = { note: CANNOT_SHOW, key: CANNOT_SHOW };
    }
    if (isStopped || newest.get(file) !== request) return;
    file.show(next);
    drawTotal();
  };

  const showFiles = (paths) => {
    const known = new Map((files ?? []).map((file) => [file.path, file]));
    files = paths.map((path) => known.get(path) ?? createFile(path, readFile));
    title.textContent = files.length > 0 ? `${plural(files.length, "file")} changed` : "";
    say(files.length > 0 ? null : "No changes yet.");
    list.replaceChildren(...files.map((file) => file.root));
    drawTotal();
  };

  const readAll = async () => {
    try {
      if (workingDir === null) {
        const { workspace } = await host.agentServer.request({ path: `/api/conversations/${id}` });
        workingDir = workspace.working_dir;
      }
      const path = encodeURIComponent(workingDir);
      const changes = await host.agentServer.request({ path: `/api/git/changes?path=${path}` });
      if (isStopped) return;
      showFiles([...new Set(changes.map((change) => change.path))]);
    } catch (error) {
      report("could not read the changes", error);
      if (!isStopped) say(READ_FAILED, true);
      return;
    }
    const waiting = files.filter((file, index) => index < MAX_COUNTED_FILES || newest.has(file));
    const readNext = async () => {
      while (waiting.length > 0 && !isStopped) await readFile(waiting.shift());
    };
    await Promise.all(Array.from({ length: REQUESTS_AT_ONCE }, readNext));
  };

  const read = async () => {
    isOutdated = true;
    if (isReading) return;
    isReading = true;
    while (isOutdated && !isStopped) {
      isOutdated = false;
      await readAll();
    }
    isReading = false;
  };

  say("Reading the changes…");
  read();
  return {
    id,
    read,
    stop() {
      isStopped = true;
      container.replaceChildren();
    },
  };
}

/** The buttons, or null when there is nothing to offer. */
function drawReplies(replies) {
  const { suggestions, isSending, error } = replies.offered();
  if (suggestions.length === 0) return null;
  const buttons = suggestions.map((text) =>
    element("button", {
      type: "button",
      textContent: text,
      disabled: isSending,
      onclick: () => replies.send(text),
    }),
  );
  const row = element("div", {}, ...buttons);
  row.dataset.chatExtras = "replies";
  if (error) {
    const alert = element("p", { textContent: error });
    alert.setAttribute("role", "alert");
    row.append(alert);
  }
  return row;
}

export function activate(host) {
  if (host.apiVersion !== "1") throw new Error(`${NAME} needs host API 1`);

  const panels = new Set();
  const changes = new Set();
  const viewer = enlargeImages();
  let replies = null;
  let images = null;
  let row = null;
  let frame = null;

  const drawPanel = ({ container, conversationId }) => {
    const drawn = replies?.id === conversationId ? drawReplies(replies) : null;
    const panel = element("div", {}, drawn ?? "No suggested replies.");
    panel.dataset.chatExtras = "panel";
    container.replaceChildren(panel);
  };

  const readChanges = (id) => changes.forEach((tab) => tab.id === id && tab.read());

  const placeRow = () => {
    const chatBox = document.querySelector(CHAT_BOX);
    if (row && chatBox && row.parentElement !== chatBox) chatBox.prepend(row);
  };

  const draw = () => {
    row?.remove();
    row = replies ? drawReplies(replies) : null;
    placeRow();
    panels.forEach(drawPanel);
  };

  const sync = () => {
    const id = conversationIdFrom(location.pathname);
    if (id !== (replies?.id ?? null)) {
      replies?.stop();
      images?.stop();
      viewer.close();
      replies = null;
      images = id ? followImages(host, id, () => replies.version(), sync) : null;
      // Draws only once it is assigned: the history arrives while it starts
      if (id) replies = followReplies(host, id, () => replies && draw(), () => readChanges(id));
      draw();
    }
    placeRow();
    placeLogOut();
    images?.sync();
    viewer.sync();
  };

  const observer = new MutationObserver(() => {
    frame ??= requestAnimationFrame(() => {
      frame = null;
      sync();
    });
  });

  const styles = element("style", { textContent: STYLES });
  styles.dataset.chatExtras = "styles";
  document.head.append(styles);

  const removeChanges = host.registerConversationPanel?.({
    id: "changes",
    title: "Changes",
    mount({ container, conversationId }) {
      const tab = followChanges(host, conversationId, container);
      changes.add(tab);
      return () => {
        changes.delete(tab);
        tab.stop();
      };
    },
  });
  const removePanel = host.registerConversationPanel?.({
    id: "replies",
    title: "Replies",
    mount(panel) {
      panels.add(panel);
      drawPanel(panel);
      return () => {
        panels.delete(panel);
        panel.container.replaceChildren();
      };
    },
  });

  sync();
  observer.observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["src"],
  });

  return () => {
    observer.disconnect();
    if (frame !== null) cancelAnimationFrame(frame);
    replies?.stop();
    images?.stop();
    viewer.stop();
    row?.remove();
    document.querySelectorAll(LOG_OUT).forEach((link) => link.remove());
    changes.forEach((tab) => tab.stop());
    changes.clear();
    styles.remove();
    removeChanges?.();
    removePanel?.();
  };
}
