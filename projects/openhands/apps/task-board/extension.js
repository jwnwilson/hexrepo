// The task board's page inside OpenHands, as one file because OpenHands loads only
// one. It draws what /board-api/ answers. Columns, labels, hints and errors about
// tasks are decided there, in src/notion_station/board.py.

const HOME = "/extensions/task-board/board";
const REFRESH_MS = 15_000;
const TIMEOUT_MS = 120_000; // Longer than the server waits for Notion
const MAX_TITLE = 200; // As in board.py
const MAX_REPLY = 1900;
const NOT_REACHED = "The task board can't be reached. Try again.";
const SIGNED_OUT = "signedOut";
const UNSAVED = "This task has unsaved changes. Open it and save them first.";
const EMPTY = {};

// The request to the server

const problem = (error, message) => ({ error, message });

/** Resolves to {ok} or to {error, message}, and never throws. */
async function ask(request) {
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
 * what is wrong now. `loaded` hears of each good answer first.
 */
function keepFresh(load, draw, loaded) {
  let shown = { value: null, at: null, trouble: null };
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

// Parts of the page

/** Text goes in as text, never as HTML: it comes from Notion and from agents. */
function element(tag, { dataset, attributes, ...properties } = {}, ...children) {
  const made = Object.assign(document.createElement(tag), properties);
  Object.assign(made.dataset, dataset);
  for (const [name, value] of Object.entries(attributes ?? {})) made.setAttribute(name, value);
  made.append(...children);
  return made;
}

/** Only touches the page when something differs, so that nothing jumps while someone reads or types. */
function drawer(node, make) {
  let last = null;
  return (...values) => {
    const next = JSON.stringify(values);
    if (next === last) return;
    last = next;
    node.replaceChildren(...make(...values));
  };
}

const quiet = (text) => element("span", { className: "quiet", textContent: text });

const newTab = (href, text) =>
  element("a", { href, textContent: text, target: "_blank", rel: "noopener noreferrer" });

/** Moves inside OpenHands, without loading it again. */
function pageLink(href, navigate, properties, ...children) {
  const link = element("a", { href, ...properties }, ...children);
  link.addEventListener("click", (event) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(href);
  });
  return link;
}

/** Being signed out ends with the next good answer. Other refusals are about what the owner tried. */
const unlessSignedOut = (refusal) => (refusal?.error === SIGNED_OUT ? null : refusal);

/** What is wrong now comes before what went wrong earlier. */
const troubleNow = (refusal, now, at) => (now ? [now, at] : [refusal, null]);

/** What went wrong, and how old what is still shown is. */
function drawTrouble(trouble, at) {
  if (!trouble) return [];
  const box = element("p", { className: "trouble", attributes: { role: "alert" } }, trouble.message);
  // In another tab, because leaving this one would lose what was typed
  if (trouble.error === SIGNED_OUT) box.append(" ", newTab("/", "Sign in again"), ", then come back to this tab.");
  if (at) {
    const time = at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    box.append(` Last updated ${time}.`);
  }
  return [box];
}

// The board

function openBoard(root, memory, navigate) {
  let dragged = null;
  let moving = null;
  let refusal = null;

  const state = element("p", { className: "quiet" });
  const trouble = element("div");
  const showTrouble = drawer(trouble, drawTrouble);
  const columns = element("div", { className: "columns" });
  root.append(
    element("header", {}, element("h1", { textContent: "Agent tasks" }), state),
    trouble,
    columns,
  );

  const move = async (card, { title, drop }) => {
    refusal = null;
    moving = { card, title };
    fresh.draw();
    const answer = await fresh.change(() => ask({ do: "move", id: card.id, from: card.status, to: drop }));
    if ("error" in answer) refusal = answer;
    moving = null;
    // It stays there, even if the refresh fails
    if ("ok" in answer) {
      const moved = { card: { ...card, status: drop }, title };
      fresh.update((list) => ({ ...list, columns: columnsNow(list.columns, moved) }));
    } else {
      fresh.draw();
    }
    await fresh.refresh();
  };

  const accepts = ({ drop }) => dragged !== null && moving === null && drop !== null && drop !== dragged.status;
  const drag = (card) => {
    dragged = card;
    for (const each of columns.children) each.toggleAttribute("data-accepts", accepts(each.column));
    if (!card) fresh.draw();
  };
  const drop = (column) => {
    const card = dragged;
    // Or To Do would start an agent on the old text
    const isUnsaved = Boolean(memory.get(card.id)?.draft.base);
    if (isUnsaved) refusal = problem("unsaved", UNSAVED);
    drag(null);
    if (!isUnsaved) move(card, column);
  };
  const drawColumns = drawer(columns, (list, now) =>
    columnsNow(list, now).map((column) => drawColumn(column, { navigate, accepts, drag, drop })),
  );

  const fresh = keepFresh(
    () => ask({ do: "list" }),
    ({ value: list, at, trouble: now }) => {
      showTrouble(...troubleNow(refusal, now, at));
      if (!list) {
        state.textContent = now ? "" : "Loading tasks…";
        return;
      }
      const isEmpty = list.columns.every(({ cards }) => cards.length === 0);
      const service = list.isOn ? "Service: on" : list.notice;
      state.textContent = isEmpty ? `${service} No tasks yet. Add one in Notion.` : service;
      // Drawing now would take away the card that is being dragged
      if (dragged) return;
      const focused = document.activeElement?.dataset.card;
      drawColumns(list.columns, moving);
      if (focused) [...columns.querySelectorAll("a")].find(({ dataset }) => dataset.card === focused)?.focus();
    },
    () => {
      refusal = unlessSignedOut(refusal);
    },
  );
  fresh.draw();
  return fresh.stop;
}

/** With a moving card where it was dropped, until the server has answered. */
function columnsNow(columns, moving) {
  if (!moving) return columns;
  return columns.map((column) => {
    const others = column.cards.filter(({ id }) => id !== moving.card.id);
    const isHere = column.title === moving.title;
    return { ...column, cards: isHere ? [{ ...moving.card, note: "" }, ...others] : others };
  });
}

function drawColumn(column, { navigate, accepts, drag, drop }) {
  const { title, cards } = column;
  const heading = element("h2", { textContent: `${title} ` }, quiet(String(cards.length)));
  const node = element("section", { attributes: { "aria-label": title } }, heading);
  node.column = column;
  node.addEventListener("dragover", (event) => {
    if (accepts(column)) event.preventDefault();
  });
  node.addEventListener("drop", (event) => {
    if (!accepts(column)) return;
    event.preventDefault();
    drop(column);
  });
  for (const card of cards) {
    const properties = { className: "card", draggable: true, dataset: { card: card.id } };
    const parts = [element("span", { textContent: card.title }), ...(card.note ? [quiet(card.note)] : [])];
    const link = pageLink(`${HOME}/${card.id}`, navigate, properties, ...parts);
    link.addEventListener("dragstart", (event) => {
      event.dataTransfer?.setData("text/plain", card.title); // Firefox needs some
      drag(card);
    });
    link.addEventListener("dragend", () => drag(null));
    node.append(link);
  }
  return node;
}

// What the owner typed and hasn't saved or sent. Kept as long as OpenHands is open

const withoutEdit = ({ reply, after }) => ({ reply, after });
const withoutReply = ({ title, text, base }) => ({ title, text, base });

/** Only what differs from the task, or null. */
function changesOf(draft, task) {
  const title = draft.title?.trim();
  const text = draft.text?.trim();
  const changes = {
    ...(title !== undefined && title !== task.title && { title }),
    ...(text !== undefined && text !== task.text && { text }),
  };
  return Object.keys(changes).length > 0 ? changes : null;
}

/** Whether the edit has arrived, though perhaps its answer hasn't. */
const isSaved = ({ base, ...draft }, task) =>
  Boolean(base) && (base.title !== task.title || base.text !== task.text) && !changesOf(draft, task);

const excess = (text, most) => {
  const over = [...text.trim()].length - most;
  return over > 0 ? `${over} character${over === 1 ? "" : "s"} too long.` : "";
};

/** Whether someone else changed the words being edited. Not if they are now the same. */
function isOutdated({ base, title, text }, task) {
  if (!base) return false;
  const isNew = (now, before, mine = before) => now !== before && now !== mine?.trim();
  return isNew(task.title, base.title, title) || isNew(task.text, base.text, text);
}

// One task

function openTask(root, id, memory, navigate) {
  // One for each task, also while a reply is on its way and another page is open
  const kept = memory.get(id) ?? { draft: EMPTY, isBusy: false, refusal: null, redraw() {} };
  memory.set(id, kept);
  let parts = null;

  const trouble = element("div");
  const showTrouble = drawer(trouble, drawTrouble);
  const body = element("div", { className: "task" });
  root.append(pageLink(HOME, navigate, { textContent: "← All tasks" }), trouble, body);

  const setDraft = (draft) => {
    kept.draft = draft;
    fresh.draw();
  };
  /** Shows the task as it is after a change, or why there was none. */
  const run = async (request) => {
    kept.isBusy = true;
    kept.refusal = null;
    kept.redraw();
    const answer = await fresh.change(() => ask({ ...request, id }));
    const task = answer.ok ?? answer.task;
    // Words that clash get an explanation of their own
    const isClash = task && changesOf(kept.draft, task) && isOutdated(kept.draft, task);
    // An earlier try had arrived
    const isDone = request.do === "save" && task && isSaved(kept.draft, task);
    kept.isBusy = false;
    kept.refusal = "ok" in answer || isClash || isDone ? null : answer;
    return isDone ? { ok: task } : answer;
  };
  /** `finish` clears the draft first, so that the page never shows both. */
  const send = async (request, finish) => {
    const answer = await run(request);
    if ("ok" in answer) kept.draft = finish(kept.draft);
    kept.redraw(answer.ok ?? answer.task);
    return answer;
  };

  const draw = ({ value: task, at, trouble: now }) => {
    showTrouble(...troubleNow(kept.refusal, now, at));
    if (!task) {
      const typed = [kept.draft.title, kept.draft.text, kept.draft.reply].filter(Boolean);
      // So that nothing typed is lost with a deleted task
      body.textContent = now ? typed.join("\n\n") : "Loading the task…";
      return;
    }
    if (!parts) {
      parts = [wordsOf, messagesOf, replyOf].map((make) => make({ kept, setDraft, send }));
      body.replaceChildren(...parts.flatMap(({ nodes }) => nodes));
    }
    for (const part of parts) part.draw(task);
  };
  const fresh = keepFresh(
    () => ask({ do: "read", id }),
    draw,
    (task) => {
      kept.refusal = unlessSignedOut(kept.refusal);
      if (isSaved(kept.draft, task)) kept.draft = withoutEdit(kept.draft);
    },
  );
  kept.redraw = (task) => {
    if (task) fresh.show(task);
    else fresh.draw();
  };
  fresh.draw();
  return () => {
    fresh.stop();
    // The next page sets its own
    kept.redraw = () => {};
  };
}

let nextField = 0;

function labelled(name, field) {
  nextField += 1;
  field.id = `task-board-${nextField}`;
  return element("div", { className: "labelled" }, element("label", { htmlFor: field.id, textContent: name }), field);
}

/** Leaves the cursor alone unless the words really differ. */
function setValue(field, value) {
  if (field.value !== value) field.value = value;
}

function wordsOf({ kept, setDraft, send }) {
  let task = null;
  let chosen = null;
  const title = element("input", { type: "text" });
  const titleHint = element("p", { className: "quiet" });
  const text = element("textarea", { className: "description" });
  const status = element("select");
  const change = element("button", { type: "button", textContent: "Change status" });
  const statusHint = element("p", { className: "quiet" });
  const links = element("p", { className: "links" });
  const note = element("p", { className: "quiet" });
  const conflict = element("div");
  const save = element("button", { type: "button", className: "primary", textContent: "Save" });

  const type = (typed) => {
    const now = { title: task.title, text: task.text };
    // What the owner started from. A new start if nothing was changed yet
    const base = changesOf(kept.draft, task) ? (kept.draft.base ?? now) : now;
    const draft = { ...kept.draft, ...typed, base };
    const isUntouched = (draft.title ?? task.title) === task.title && (draft.text ?? task.text) === task.text;
    setDraft(isUntouched ? withoutEdit(draft) : draft);
  };
  title.addEventListener("input", () => type({ title: title.value }));
  text.addEventListener("input", () => type({ text: text.value }));

  save.addEventListener("click", async () => {
    const changes = changesOf(kept.draft, task);
    const from = kept.draft.base;
    const answer = await send({ do: "save", version: task.version, ...changes }, withoutEdit);
    const newer = answer.task;
    // The service may only have moved the task on
    if (newer && newer.title === from.title && newer.text === from.text) {
      await send({ do: "save", version: newer.version, ...changes }, withoutEdit);
    }
  });
  status.addEventListener("change", () => {
    chosen = status.value;
    kept.redraw();
  });
  // Not at once: the arrow keys pass To Do on the way to Done, and that starts an agent
  change.addEventListener("click", async () => {
    await send({ do: "save", version: task.version, status: chosen }, (draft) => draft);
    chosen = null;
    kept.redraw();
  });

  const drawStatuses = drawer(status, (names) => names.map((name) => element("option", { value: name, textContent: name })));
  const drawLinks = drawer(links, (pull, conversation) => [
    ...(pull ? [newTab(pull, "Pull request")] : []),
    ...(conversation ? [newTab(conversation, "Conversation")] : []),
  ]);
  const drawConflict = drawer(conflict, (newer) => (newer ? [drawClash(newer, kept, setDraft)] : []));

  return {
    nodes: [labelled("Title", title), titleHint, labelled("Status", status), change, statusHint, links, labelled("Description", text), note, conflict, save],
    draw(next) {
      task = next;
      const { draft, isBusy } = kept;
      const changes = changesOf(draft, task);
      const isClash = changes !== null && isOutdated(draft, task);
      setValue(title, draft.title ?? task.title);
      setValue(text, draft.text ?? task.text ?? "");
      title.readOnly = isBusy;
      text.readOnly = isBusy || task.text === null;
      note.textContent = task.text === null ? "This text can't be edited here. Edit it in Notion." : "";
      drawStatuses(task.statuses);
      if (chosen === task.status || !task.statuses.includes(chosen)) chosen = null;
      status.value = chosen ?? task.status;
      change.hidden = chosen === null;
      change.disabled = isBusy || changes !== null;
      // Moving it to To Do first would start an agent on the old text
      status.disabled = isBusy || changes !== null;
      statusHint.textContent = changes ? "Save your changes before you change the status." : "";
      drawLinks(task.pullRequest, task.conversation);
      drawConflict(isClash ? { title: task.title, text: task.text } : null);
      titleHint.textContent = excess(title.value, MAX_TITLE);
      save.disabled = changes === null || isClash || isBusy || titleHint.textContent !== "";
    },
  };
}

function drawClash(newer, kept, setDraft) {
  const choice = (textContent, draft) => {
    const button = element("button", { type: "button", textContent });
    button.addEventListener("click", () => setDraft(draft(kept.draft)));
    return button;
  };
  return element(
    "section",
    { className: "message", attributes: { "aria-label": "The new version" } },
    element("p", {
      attributes: { role: "alert" },
      textContent: "This task changed in Notion while you were editing. Your text is still here.",
    }),
    quiet("The new version:"),
    element("p", { className: "words", textContent: `${newer.title}\n\n${newer.text ?? ""}` }),
    element(
      "div",
      { className: "links" },
      choice("Use mine", (draft) => ({ ...draft, base: newer })),
      choice("Use the new one", withoutEdit),
    ),
  );
}

function messagesOf() {
  const list = element("div", { className: "messages" });
  const draw = drawer(list, (messages) =>
    messages.length > 0 ? messages.map(drawMessage) : [quiet("No messages yet.")],
  );
  return {
    nodes: [element("h2", { textContent: "Messages" }), list],
    draw: (task) => draw(task.messages),
  };
}

function drawMessage({ author, writtenAt, parts }) {
  const time = new Date(writtenAt).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  const words = parts.map(({ text, link }) => (link ? newTab(link, text) : text));
  return element(
    "article",
    { className: "message" },
    element("p", {}, element("strong", { textContent: author }), " ", quiet(time)),
    element("p", { className: "words" }, ...words),
  );
}

function replyOf({ kept, setDraft, send }) {
  let task = null;
  const box = element("textarea");
  const hint = element("p", { className: "quiet" });
  const button = element("button", { type: "button", className: "primary", textContent: "Send" });

  box.addEventListener("input", () => {
    const { reply = "", after } = kept.draft;
    const isSame = box.value.trim() === reply.trim();
    setDraft({ ...withoutReply(kept.draft), reply: box.value, ...(isSame && { after }) });
  });
  button.addEventListener("click", () => {
    // The same for every try with the same words, so that the server can tell
    // whether an earlier one arrived
    const { reply, after = task.messages.at(-1)?.id ?? null } = kept.draft;
    kept.draft = { ...kept.draft, after };
    send({ do: "reply", text: reply, after }, withoutReply);
  });

  return {
    nodes: [labelled("Reply", box), hint, button],
    draw(next) {
      task = next;
      const reply = kept.draft.reply ?? "";
      setValue(box, reply);
      box.disabled = !task.reply.isOpen;
      box.readOnly = kept.isBusy;
      // The agent would carry on with the old text
      const isUnsaved = changesOf(kept.draft, task) !== null;
      const problemNow = excess(reply, MAX_REPLY) || (isUnsaved && reply ? "Save your changes before you reply." : "");
      hint.textContent = problemNow || task.reply.hint;
      button.disabled = !task.reply.isOpen || kept.isBusy || reply.trim() === "" || problemNow !== "";
    },
  };
}

const STYLES = `
.task-board { container-type: inline-size; max-width: 80rem; margin: 0 auto; padding: 1rem; color: var(--oh-foreground, #EEF2F7); font-size: 0.875rem; line-height: 1.5; }
.task-board h1, .task-board h2 { margin: 0; color: var(--oh-contrast, #FFF); font-weight: 600; }
.task-board h1 { font-size: 1.25rem; }
.task-board h2 { font-size: 0.875rem; }
.task-board p { margin: 0; }
.task-board :is(p, div):empty { display: none; }
.task-board a { color: var(--oh-contrast, #FFF); text-decoration: underline; text-underline-offset: 2px; }
.task-board header { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0.25rem 1rem; }
.task-board .quiet { color: var(--oh-muted, #A3B0C4); font-weight: 400; font-size: 0.8125rem; }
.task-board .trouble { margin-top: 1rem; padding: 0.75rem 1rem; border: 1px solid var(--oh-danger, #E76A5E); border-radius: 12px; background: var(--oh-danger-soft, rgba(231, 106, 94, 0.1)); }
.task-board .columns { display: grid; grid-template-columns: minmax(0, 1fr); align-items: start; gap: 1rem; margin-top: 1rem; }
@container (width >= 40rem) { .task-board .columns { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@container (width >= 50rem) { .task-board .columns { grid-template-columns: repeat(5, minmax(0, 1fr)); } }
.task-board .columns section { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.5rem; padding: 0.75rem; border: 1px solid var(--oh-border-subtle, #383F50); border-radius: 12px; }
.task-board .columns section[data-accepts] { border-color: var(--oh-focus, #FFF); background: var(--oh-interactive-hover, transparent); }
.task-board .card, .task-board .message { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.25rem; padding: 0.75rem; border: 1px solid var(--oh-border, #4B5468); border-radius: 8px; background: var(--oh-color-base-secondary, #21252F); }
.task-board .card { text-decoration: none; overflow-wrap: anywhere; }
.task-board .card:hover { background: var(--oh-surface-raised, #2C313F); }
.task-board .task { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1rem; max-width: 48rem; margin-top: 1rem; white-space: pre-wrap; }
.task-board .words { white-space: pre-wrap; overflow-wrap: anywhere; }
.task-board .labelled { display: grid; gap: 0.25rem; }
.task-board .labelled label { color: var(--oh-contrast, #FFF); font-weight: 500; }
.task-board .messages { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.5rem; }
.task-board .links { display: flex; flex-wrap: wrap; gap: 0.5rem 1rem; }
.task-board input, .task-board select, .task-board textarea, .task-board button { box-sizing: border-box; min-height: 2.25rem; padding: 0.375rem 0.75rem; border: 1px solid var(--oh-border, #4B5468); border-radius: 8px; background: var(--oh-color-base-secondary, #21252F); color: var(--oh-contrast, #FFF); font: inherit; }
.task-board input, .task-board textarea { width: 100%; }
.task-board select { width: fit-content; }
.task-board textarea { min-height: 6rem; resize: vertical; }
.task-board .description { min-height: 12rem; }
.task-board button { justify-self: start; cursor: pointer; }
.task-board button.primary { border-color: transparent; background: var(--oh-color-primary, #FFF); color: var(--oh-accent-foreground, #0B0E14); }
.task-board :is(input, select, textarea, button):disabled { cursor: not-allowed; opacity: 0.5; }
.task-board :is(a, input, select, textarea, button):focus-visible { outline: 2px solid var(--oh-focus, #FFF); outline-offset: 2px; }
`;

export function activate(host) {
  if (host.apiVersion !== "1") throw new Error("task-board needs host API 1");
  const memory = new Map();
  return host.registerPage("board", ({ container, path, navigate }) => {
    const styles = element("style", { textContent: STYLES });
    const root = element("div", { className: "task-board" });
    document.head.append(styles);
    container.append(root);
    const id = path.replaceAll("/", "");
    const stop = id ? openTask(root, id, memory, navigate) : openBoard(root, memory, navigate);
    return () => {
      stop();
      styles.remove();
      root.remove();
    };
  });
}
