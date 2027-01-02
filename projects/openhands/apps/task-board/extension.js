// Built from src by npm run build, so change that instead. Includes marked (MIT licence).
// Copyright (c) 2018+, MarkedJS. Copyright (c) 2011-2018, Christopher Jeffrey. https://github.com/markedjs/marked

// src/server.js
var REFRESH_MS = 15e3;
var TIMEOUT_MS = 12e4;
var NOT_REACHED = "The task board can't be reached. Try again.";
var SIGNED_OUT = "signedOut";
var problem = (error, message) => ({ error, message });
async function ask(request) {
  try {
    const response = await fetch("/board-api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
      signal: AbortSignal.timeout(TIMEOUT_MS)
    });
    if (response.status === 401) return problem(SIGNED_OUT, "You've been signed out.");
    if (response.ok) return await response.json();
  } catch {
  }
  return problem("unreachable", NOT_REACHED);
}
function keepFresh(load, draw2, loaded, start = null) {
  let shown = { value: start, at: null, trouble: null };
  let underway = null;
  let changes = 0;
  let isStopped = false;
  const set = (next) => {
    if (isStopped) return;
    shown = next;
    draw2(shown);
  };
  const show = (value) => {
    loaded(value);
    set({ value, at: /* @__PURE__ */ new Date(), trouble: null });
  };
  const loadOnce = async () => {
    const before = changes;
    const answer = await load();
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
    }
  };
}

// src/dom.js
function element(tag, { dataset, attributes, ...properties } = {}, ...children) {
  const made = Object.assign(document.createElement(tag), properties);
  Object.assign(made.dataset, dataset);
  for (const [name, value] of Object.entries(attributes ?? {})) made.setAttribute(name, value);
  made.append(...children);
  return made;
}
function drawer(node, make) {
  let last = null;
  return (...values) => {
    const next = JSON.stringify(values);
    if (next === last) return;
    last = next;
    node.replaceChildren(...make(...values));
  };
}
var quiet = (text) => element("span", { className: "quiet", textContent: text });
var newTab = (href, text, ...rest) => element("a", { href, target: "_blank", rel: "noopener noreferrer" }, text, ...rest);
function button(name, onClick, className = "") {
  const made = element("button", { type: "button", className, textContent: name });
  made.addEventListener("click", onClick);
  return made;
}
function iconButton(name, icon, onClick) {
  const made = button("", onClick, "icon");
  made.append(drawIcon(icon));
  rename(made, name);
  return made;
}
function rename(node, name) {
  node.title = name;
  node.setAttribute("aria-label", name);
}
function pageLink(href, navigate, properties, ...children) {
  const link = element("a", { href, ...properties }, ...children);
  link.addEventListener("click", (event) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(href);
  });
  return link;
}
var nextField = 0;
function labelled(name, field) {
  nextField += 1;
  field.id = `task-board-${nextField}`;
  return element("div", { className: "labelled" }, element("label", { htmlFor: field.id, textContent: name }), field);
}
function setValue(field, value) {
  if (field.value !== value) field.value = value;
  fit(field);
}
function fit(field) {
  field.style.height = "auto";
  if (field.scrollHeight) field.style.height = `${field.scrollHeight + 2}px`;
}
var unlessSignedOut = (refusal) => refusal?.error === SIGNED_OUT ? null : refusal;
var troubleNow = (refusal, now, at2) => now ? [now, at2] : [refusal, null];
function drawTrouble(trouble, at2) {
  if (!trouble) return [];
  const box = element("p", { className: "trouble", attributes: { role: "alert" } }, trouble.message);
  if (trouble.error === SIGNED_OUT) box.append(" ", newTab("/", "Sign in again"), ", then come back to this tab.");
  if (at2) {
    const time = at2.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    box.append(` Last updated ${time}.`);
  }
  return [box];
}
var SVG = "http://www.w3.org/2000/svg";
var ICONS = {
  close: ["M4 4l8 8M12 4l-8 8"],
  expand: ["M9.5 2.5h4v4M6.5 13.5h-4v-4M13.5 2.5l-4.5 4.5M2.5 13.5l4.5-4.5"],
  shrink: ["M13 7H9V3M3 9h4v4M9 7l4.5-4.5M7 9l-4.5 4.5"],
  outside: ["M6 3H3v10h10v-3M9 3h4v4M13 3L7.5 8.5"],
  archive: ["M2.5 3.5h11v3h-11zM3.5 6.5v6h9v-6M6.5 9h3"],
  down: ["M4 6.5l4 4 4-4"]
};
function drawSvg(className, ...shapes) {
  const svg = document.createElementNS(SVG, "svg");
  for (const [name, value] of Object.entries({ viewBox: "0 0 16 16", class: className, "aria-hidden": "true" })) {
    svg.setAttribute(name, value);
  }
  for (const [tag, attributes] of shapes) {
    const shape = document.createElementNS(SVG, tag);
    for (const [name, value] of Object.entries(attributes)) shape.setAttribute(name, value);
    svg.append(shape);
  }
  return svg;
}
var drawIcon = (name) => drawSvg("line", ...ICONS[name].map((d) => ["path", { d }]));
var TONES = {
  Backlog: "later",
  "To Do": "next",
  "In Progress": "working",
  Blocked: "yours",
  "In Review": "yours",
  "Needs you": "yours",
  Done: "done",
  Closed: "closed"
};
var ring = (more) => ["circle", { cx: 8, cy: 8, r: 5.5, ...more }];
var GLYPHS = {
  later: [ring({ "stroke-dasharray": "2.2 2.12" })],
  next: [ring()],
  working: [ring(), ["path", { d: "M8 5a3 3 0 0 1 0 6z", class: "solid" }]],
  yours: [ring({ class: "solid" }), ["path", { d: "M8 5.2v3.4M8 10.7v.1", class: "cut" }]],
  done: [ring({ class: "solid" }), ["path", { d: "M5.6 8.2l1.7 1.7 3.2-3.5", class: "cut" }]],
  closed: [ring(), ["path", { d: "M4.2 11.8l7.6-7.6" }]]
};
var toneOf = (status) => TONES[status] ?? "yours";
var drawGlyph = (tone) => drawSvg(`glyph ${tone}`, ...GLYPHS[tone]);

// src/dialog.js
function openDialog(root, name, className, close, ...children) {
  const dialog = element("dialog", { className, tabIndex: -1, attributes: { "aria-label": name } }, ...children);
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });
  let isPressedOutside = false;
  dialog.addEventListener("pointerdown", ({ target }) => {
    isPressedOutside = target === dialog;
  });
  dialog.addEventListener("click", ({ target }) => {
    if (target === dialog && isPressedOutside) close();
  });
  root.append(dialog);
  dialog.showModal();
  dialog.focus();
  return dialog;
}
function closeDialog(dialog) {
  dialog.close();
  dialog.remove();
}

// src/archive.js
var NOTICE_MS = 1e4;
var EXPLANATION = "These stay in Notion, but agents don't take them. Restoring one puts it back in its column.";
var setArchived = (ask2, id, isArchived) => ask2({ do: "archive", id, isArchived });
function drawNotice(root, memory, undo) {
  const node = element("div", { className: "notice", attributes: { role: "status" } });
  root.append(node);
  let timer = null;
  const draw2 = () => {
    clearTimeout(timer);
    const { notice } = memory;
    const left = notice ? notice.until - Date.now() : 0;
    node.replaceChildren();
    if (left <= 0) return;
    node.append(
      element("span", {}, "Archived ", element("strong", { textContent: notice.title })),
      button("Undo", () => {
        memory.notice = null;
        draw2();
        undo(notice);
      })
    );
    timer = setTimeout(draw2, left);
  };
  draw2();
  return {
    show({ id, title }) {
      memory.notice = { id, title, until: Date.now() + NOTICE_MS };
      draw2();
    },
    clear(id) {
      if (memory.notice?.id !== id) return;
      memory.notice = null;
      draw2();
    },
    stop: () => clearTimeout(timer)
  };
}
async function openArchive(root, { ask: ask2, address: address2, navigate }, restored) {
  const leave = () => closeDialog(dialog);
  const trouble = element("div");
  const list = element("ul", { className: "archive" }, quiet("Loading archived tasks…"));
  const heading = element("header", {}, element("h2", { textContent: "Archived tasks" }), iconButton("Close", "close", leave));
  const body = element("div", { className: "archive-body" }, element("p", { className: "quiet", textContent: EXPLANATION }), trouble, list);
  const dialog = openDialog(root, "Archived tasks", "small", leave, heading, body);
  const drawRow = (card) => {
    const restore = button("Restore", async () => {
      restore.disabled = true;
      const answer2 = await setArchived(ask2, card.id, false);
      restore.disabled = false;
      trouble.replaceChildren(...drawTrouble("ok" in answer2 ? null : answer2));
      if (!("ok" in answer2)) return;
      const next = row.nextElementSibling ?? row.previousElementSibling;
      row.remove();
      if (list.children.length === 0) list.append(quiet("No archived tasks."));
      (next?.querySelector("button") ?? dialog).focus();
      restored(card.id);
    });
    restore.setAttribute("aria-label", `Restore ${card.title}`);
    const glyph = drawGlyph(toneOf(card.status));
    const words = element("div", {}, pageLink(address2(card.id), navigate, { textContent: card.title }), quiet(card.status));
    const row = element("li", {}, glyph, words, restore);
    return row;
  };
  const answer = await ask2({ do: "archived" });
  if (!("ok" in answer)) {
    list.replaceChildren();
    trouble.replaceChildren(...drawTrouble(answer));
    return;
  }
  const { cards } = answer.ok;
  list.replaceChildren(...cards.length > 0 ? cards.map(drawRow) : [quiet("No archived tasks.")]);
}

// src/stored.js
function remembered(key) {
  try {
    return document.defaultView.localStorage.getItem(key);
  } catch {
    return null;
  }
}
function remember(key, value) {
  try {
    const { localStorage } = document.defaultView;
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
  }
}

// src/closed.js
var KEY = "task-board.show-closed";
function closedSwitch(refresh) {
  let isShown = remembered(KEY) !== null;
  const name = () => isShown ? "Hide closed" : "Show closed";
  const node = button(name(), () => {
    isShown = !isShown;
    remember(KEY, isShown ? "yes" : null);
    node.textContent = name();
    refresh();
  });
  return { node, isShown: () => isShown };
}

// src/ask.js
function askFor(root, { title, explanation, label, placeholder = "", action, value, type = "url" }, save) {
  const leave = () => closeDialog(dialog);
  const field = element("input", { type, value: value ?? "", placeholder });
  const trouble = element("div");
  const use = button(action, () => {
  }, "primary");
  use.type = "submit";
  const form = element(
    "form",
    { noValidate: true },
    element("p", { textContent: explanation }),
    labelled(label, field),
    trouble,
    element("div", { className: "actions" }, button("Cancel", leave), use)
  );
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    use.disabled = true;
    const answer = await save(field.value.trim());
    use.disabled = false;
    if ("ok" in answer) leave();
    else trouble.replaceChildren(...drawTrouble(answer));
  });
  const heading = element("header", {}, element("h2", { textContent: title }), iconButton("Close", "close", leave));
  const dialog = openDialog(root, title, "small", leave, heading, form);
  field.select();
}

// src/projects.js
var KEY2 = "task-board.project";
var ALL = "";
var WORDS = {
  title: "Change the default project",
  explanation: "Tasks without a project in Notion start in this one. If Pi Roam has no project with this name, it is created with the next task. Sessions that exist already stay where they are.",
  label: "Name of the project",
  action: "Save",
  type: "text"
};
var isSame = (one, other) => one.toLowerCase() === other.toLowerCase();
function projectBar(root, choose, save) {
  let projects = null;
  let picked = remembered(KEY2) ?? ALL;
  const filter = element("select");
  filter.addEventListener("change", () => {
    picked = filter.value;
    remember(KEY2, picked);
    choose();
  });
  const current = element("span");
  const change = button("Change", () => askFor(root, { ...WORDS, value: projects.default }, save));
  change.setAttribute("aria-label", "Change default project");
  const field = labelled("Project", filter);
  const node = element("div", { className: "projects", hidden: true }, field, element("div", {}, current, change));
  const drawOptions = drawer(
    filter,
    (names) => [["All projects", ALL], ...names.map((name) => [name, name])].map(
      ([textContent, value]) => element("option", { textContent, value })
    )
  );
  const drawDefault = drawer(current, (name) => [quiet("Default project: "), name]);
  return {
    node,
    draw(next) {
      projects = next;
      node.hidden = !projects;
      if (!projects) return;
      const spelled = projects.names.find((name) => isSame(name, picked));
      const isMissing = picked !== ALL && spelled === void 0;
      drawOptions(isMissing ? [...projects.names, picked] : projects.names);
      filter.value = spelled ?? picked;
      drawDefault(projects.default);
    },
    isFiltering: () => projects !== null && picked !== ALL,
    /** The columns with only the picked project's cards. */
    filtered(columns) {
      if (!this.isFiltering()) return columns;
      return columns.map((column) => ({ ...column, cards: column.cards.filter(({ project }) => isSame(project, picked)) }));
    }
  };
}

// src/pulls.js
var TITLE = "Pull requests";
var EXPLANATION2 = "These aren't about a task on the board. Look at one on GitHub first, then approve it here to merge it into main.";
var NONE = "No pull requests are open, apart from those of tasks.";
async function openPulls(root, { ask: ask2 }) {
  const leave = () => closeDialog(dialog);
  const trouble = element("div");
  const list = element("ul", { className: "archive" }, quiet("Loading pull requests…"));
  const heading = element("header", {}, element("h2", { textContent: TITLE }), iconButton("Close", "close", leave));
  const body = element("div", { className: "archive-body" }, element("p", { className: "quiet", textContent: EXPLANATION2 }), trouble, list);
  const dialog = openDialog(root, TITLE, "small", leave, heading, body);
  const showTrouble = (now) => trouble.replaceChildren(...drawTrouble(now));
  const drawRow = ({ number, title, url, approve: offer }) => {
    const words = element("div", {}, newTab(url, `#${number} ${title}`, drawIcon("outside")), quiet(offer.hint));
    const row = element("li", {}, words);
    if (!offer.isOpen) return row;
    const approve = button("Approve", async () => {
      approve.disabled = true;
      const answer = await ask2({ do: "approve-pull", number, commit: offer.commit });
      if ("ok" in answer) {
        showTrouble(null);
        row.replaceWith(drawRow(answer.ok.pull));
      } else {
        await load({ ...answer, message: `#${number}: ${answer.message}` });
      }
      dialog.focus();
    });
    approve.setAttribute("aria-label", `Approve #${number} ${title}`);
    row.append(approve);
    return row;
  };
  const load = async (refusal = null) => {
    const answer = await ask2({ do: "pulls" });
    showTrouble(refusal ?? ("ok" in answer ? null : answer));
    const pulls = answer.ok?.pulls ?? [];
    list.replaceChildren(...pulls.length > 0 ? pulls.map(drawRow) : "ok" in answer ? [quiet(NONE)] : []);
  };
  await load();
}

// src/tabs.js
function firstOf(columns) {
  const withCards = columns.filter(({ cards }) => cards.length > 0);
  return (withCards.find(({ title }) => toneOf(title) === "yours") ?? withCards[0] ?? columns[0])?.title;
}
function columnTabs(memory, choose, receive) {
  const node = element("nav", { className: "tabs", attributes: { "aria-label": "Columns" } });
  const drawTab = (column, isShown) => {
    const { title, cards } = column;
    const count = element("span", { className: "count" }, drawGlyph(toneOf(title)), String(cards.length));
    const name = element("span", { textContent: title });
    const tab = element("button", { type: "button", attributes: { "aria-pressed": String(isShown) } }, name, " ", count);
    tab.dataset.tone = toneOf(title);
    tab.addEventListener("click", () => {
      memory.column = title;
      choose();
    });
    receive(tab, column);
    return tab;
  };
  let first = null;
  let isSettled = false;
  const drawTabs = drawer(node, (columns, shown) => columns.map((column) => drawTab(column, column.title === shown)));
  return {
    node,
    /**
     * Returns the title of the column to show. While the board is open, it only changes when
     * the owner chooses another, or when the first fresh list replaces an old one.
     */
    draw(columns, isFresh) {
      const has = (name) => columns.some(({ title }) => title === name);
      if (!isSettled || !has(first)) first = firstOf(columns);
      isSettled ||= isFresh;
      const shown = has(memory.column) ? memory.column : first;
      const focused = [...node.children].indexOf(document.activeElement);
      drawTabs(columns, shown);
      node.children[focused]?.focus();
      return shown;
    }
  };
}

// src/view.js
var WORDS2 = {
  title: "Change the Notion view",
  explanation: "The board shows the tasks in this view, and agents on this server only take tasks from it. If another tool also takes tasks, its view must not share any with this one. In Notion, open the view and copy its address.",
  label: "Link to a Notion view",
  placeholder: "https://www.notion.so/…?v=…",
  action: "Use this view"
};
var changeView = (root, view, save) => askFor(root, { ...WORDS2, value: view?.url }, save);

// src/board.js
var UNSAVED = "This task has unsaved changes. Open it and save them first.";
var YOURS = "yours";
function openBoard(root, memory, app) {
  const { ask: ask2, address: address2, navigate } = app;
  let dragged = null;
  let moving = null;
  let refusal = null;
  const state = element("p", { className: "quiet" });
  const source = element("div", { className: "source" });
  const jump = button("", () => {
    columns.querySelector(`.${YOURS}`)?.scrollIntoView({ block: "nearest", inline: "start", behavior: "smooth" });
  }, "jump");
  const trouble = element("div");
  const showTrouble = drawer(trouble, drawTrouble);
  const columns = element("div", { className: "columns" });
  jump.hidden = true;
  const saveAnd = async (request) => {
    const answer = await fresh.change(() => ask2(request));
    if ("ok" in answer) await fresh.refresh();
    return answer;
  };
  const saveView = (link) => saveAnd({ do: "view", link });
  const projects = projectBar(
    root,
    () => fresh.draw(),
    (name) => saveAnd({ do: "project", name })
  );
  const drawSource = drawer(source, (view) => {
    const name = view && `Notion view: ${view.name}`;
    return [
      ...view ? [view.url ? newTab(view.url, name, drawIcon("outside")) : quiet(name)] : [],
      button("Change", () => changeView(root, view, saveView))
    ];
  });
  const restored = (id) => {
    notice.clear(id);
    return fresh.refresh();
  };
  const closed = closedSwitch(async () => {
    await fresh.change(async () => {
    });
    await fresh.refresh();
  });
  const archived = button(
    "Archived",
    () => openArchive(root, app, restored)
  );
  const pulls = button("Pull requests", () => openPulls(root, app));
  const leave = (card) => {
    notice.show(card);
    fresh.update((list) => list && { ...list, columns: without(list.columns, card.id) });
  };
  const archive = async (card) => {
    refusal = null;
    const answer = await fresh.change(() => setArchived(ask2, card.id, true));
    if ("ok" in answer) {
      leave(card);
    } else {
      refusal = answer;
      fresh.draw();
    }
    await fresh.refresh();
  };
  const undo = async ({ id }) => {
    const answer = await fresh.change(() => setArchived(ask2, id, false));
    refusal = "ok" in answer ? null : answer;
    await fresh.refresh();
  };
  const tools = element("div", { className: "tools" }, source, closed.node, archived, pulls);
  const heading = element("h1", { textContent: "Agent tasks" });
  root.append(element("header", { className: "top" }, heading, state, jump, tools), projects.node, trouble);
  const notice = drawNotice(root, memory, undo);
  const move = async (card, { title, drop: drop2 }) => {
    refusal = null;
    moving = { card, title };
    fresh.draw();
    const answer = await fresh.change(() => ask2({ do: "move", id: card.id, from: card.status, to: drop2 }));
    if ("error" in answer) refusal = answer;
    moving = null;
    if ("ok" in answer) {
      const moved = { card: { ...card, status: drop2 }, title };
      fresh.update((list) => ({ ...list, columns: columnsNow(list.columns, moved) }));
    } else {
      fresh.draw();
    }
    await fresh.refresh();
  };
  const isUnsaved = (id) => Boolean(memory.tasks.get(id)?.draft.base);
  const accepts = ({ drop: drop2 }) => dragged !== null && moving === null && drop2 !== null && drop2 !== dragged.status;
  const drag = (card) => {
    dragged = card;
    for (const each of [...columns.children, ...tabs.node.children]) each.toggleAttribute("data-accepts", accepts(each.column));
    if (!card) fresh.draw();
  };
  const drop = (column) => {
    const card = dragged;
    const isKept = isUnsaved(card.id);
    if (isKept) refusal = problem("unsaved", UNSAVED);
    drag(null);
    if (!isKept) move(card, column);
  };
  const receive = (node, column) => {
    node.column = column;
    node.addEventListener("dragover", (event) => {
      if (accepts(column)) event.preventDefault();
    });
    node.addEventListener("drop", (event) => {
      if (!accepts(column)) return;
      event.preventDefault();
      drop(column);
    });
  };
  const drawColumns = drawer(
    columns,
    (list, shown, unsaved) => list.map((column) => {
      const node = drawColumn(column, { unsaved, address: address2, navigate, drag, archive });
      node.toggleAttribute("data-shown", column.title === shown);
      receive(node, column);
      return node;
    })
  );
  const choose = () => {
    fresh.draw();
    const isScrolled = columns.getBoundingClientRect().top < tabs.node.getBoundingClientRect().bottom;
    if (!isScrolled) return;
    columns.style.scrollMarginTop = `${tabs.node.offsetHeight + 4}px`;
    columns.scrollIntoView({ block: "start" });
  };
  const tabs = columnTabs(memory, choose, receive);
  root.append(tabs.node, columns);
  const fresh = keepFresh(
    () => ask2({ do: "list", closed: closed.isShown() }),
    ({ value: list, at: at2, trouble: now }) => {
      memory.list = list;
      showTrouble(...troubleNow(refusal, now, at2));
      if (!list) {
        if (now) drawSource(null);
        state.textContent = now ? "" : "Loading tasks…";
        return;
      }
      projects.draw(list.projects ?? null);
      const inProject = projects.filtered(list.columns);
      state.textContent = stateOf(list, inProject);
      const count = inProject.filter(({ title }) => toneOf(title) === YOURS).flatMap(({ cards }) => cards).length;
      jump.hidden = count === 0;
      jump.textContent = count === 1 ? "1 task needs you" : `${count} tasks need you`;
      drawSource(list.view ?? null);
      if (dragged) return;
      const focused = document.activeElement?.dataset.card;
      const unsaved = list.columns.flatMap(({ cards }) => cards.map(({ id }) => id)).filter(isUnsaved);
      const drawn = columnsNow(inProject, moving);
      drawColumns(drawn, tabs.draw(drawn, at2 !== null), unsaved);
      if (focused) focusCard(focused);
    },
    () => {
      refusal = unlessSignedOut(refusal);
    },
    memory.list
  );
  const focusCard = (id) => {
    const card = [...columns.querySelectorAll("a")].find(({ dataset }) => dataset.card === id);
    card?.focus();
    if (card && document.activeElement !== card) tabs.node.querySelector('[aria-pressed="true"]')?.focus();
  };
  fresh.draw();
  const stop = () => {
    fresh.stop();
    notice.stop();
  };
  return { stop, refresh: fresh.refresh, focusCard, archived: leave, restored };
}
var isEmpty = (columns) => columns.every(({ cards }) => cards.length === 0);
function stateOf({ notice, columns }, inProject) {
  if (isEmpty(columns)) return `${notice} No tasks yet. Add one in Notion.`.trim();
  if (isEmpty(inProject)) return `${notice} No tasks in this project.`.trim();
  return notice || "Agents are taking tasks";
}
var without = (columns, id) => columns.map((column) => ({ ...column, cards: column.cards.filter((card) => card.id !== id) }));
function columnsNow(columns, moving) {
  if (!moving) return columns;
  return columns.map((column) => {
    const others = column.cards.filter(({ id }) => id !== moving.card.id);
    const isHere = column.title === moving.title;
    return { ...column, cards: isHere ? [{ ...moving.card, note: "" }, ...others] : others };
  });
}
function drawColumn(column, tools) {
  const { title, cards } = column;
  const tone = toneOf(title);
  const heading = element("h2", {}, drawGlyph(tone), `${title} `, quiet(String(cards.length)));
  const className = tone === YOURS && cards.length > 0 ? YOURS : "";
  const node = element("section", { className, attributes: { "aria-label": title } }, heading);
  node.append(...cards.map((card) => drawCard(card, tools)));
  if (cards.length === 0) node.append(element("p", { className: "quiet nothing", textContent: "No tasks here." }));
  return node;
}
function drawCard(card, { unsaved, address: address2, navigate, drag, archive }) {
  const isUnsaved = unsaved.includes(card.id);
  const properties = { className: "card", draggable: true, dataset: { card: card.id } };
  const details = [
    ...card.taskId ? [element("span", { className: "task-id", textContent: card.taskId })] : [],
    ...card.note ? [element("span", { className: "note", textContent: card.note })] : [],
    ...isUnsaved ? [element("span", { className: "note", textContent: "Unsaved changes" })] : [],
    ...(card.tags ?? []).map((tag) => element("span", { className: "tag", textContent: tag }))
  ];
  const parts = [
    element("span", { className: "name", textContent: card.title }),
    ...details.length > 0 ? [element("span", { className: "details" }, ...details)] : []
  ];
  const link = pageLink(address2(card.id), navigate, properties, ...parts);
  link.addEventListener("dragstart", (event) => {
    event.dataTransfer?.setData("text/plain", card.title);
    drag(card);
  });
  link.addEventListener("dragend", () => drag(null));
  const node = element("div", { className: "slot" }, link);
  if (card.canArchive && !isUnsaved) {
    const put = iconButton("Archive", "archive", () => {
      put.disabled = true;
      archive(card);
    });
    put.setAttribute("aria-label", `Archive ${card.title}`);
    node.append(put);
  }
  return node;
}

// src/drafts.js
var EMPTY = {};
var withoutEdit = ({ reply, after }) => ({ reply, after });
var withoutReply = ({ title, text, base }) => ({ title, text, base });
function changesOf(draft, task) {
  const title = draft.title?.trim();
  const text = draft.text?.trim();
  const changes = {
    ...title !== void 0 && title !== task.title && { title },
    ...text !== void 0 && text !== task.text && { text }
  };
  return Object.keys(changes).length > 0 ? changes : null;
}
var isSaved = ({ base, ...draft }, task) => Boolean(base) && (base.title !== task.title || base.text !== task.text) && !changesOf(draft, task);
var excess = (text, most) => {
  const over = [...text.trim()].length - most;
  return over > 0 ? `${over} character${over === 1 ? "" : "s"} too long.` : "";
};
function isOutdated({ base, title, text }, task) {
  if (!base) return false;
  const isNew = (now, before, mine = before) => now !== before && now !== mine?.trim();
  return isNew(task.title, base.title, title) || isNew(task.text, base.text, text);
}

// src/approve.js
var CHANGED = "The code changed while this task was open. Look at the pull request again.";
function approveOf({ kept, send }) {
  let task = null;
  let seen = null;
  const hint = element("p");
  const approve = button("Approve", () => send({ do: "approve", commit: seen }, (draft) => draft), "primary");
  const look = button("I looked again", () => {
    seen = task.approve.commit;
    draw2(task);
  });
  const bar = element("div", { className: "bar approve" }, hint, look, approve);
  function draw2(now) {
    task = now;
    const offer = task.approve ?? { isOpen: false, hint: "" };
    const isOpen = offer.isOpen && Boolean(offer.commit);
    if (isOpen) seen ??= offer.commit;
    const isNewer = isOpen && offer.commit !== seen;
    bar.hidden = offer.hint === "" || changesOf(kept.draft, task) !== null;
    hint.textContent = isNewer ? CHANGED : offer.hint;
    look.hidden = !isNewer;
    approve.hidden = !isOpen || isNewer;
    for (const each of [look, approve]) each.disabled = each.hidden || kept.isBusy;
  }
  return { bar, draw: draw2 };
}

// src/facts.js
var WORDS3 = {
  explanation: "Approving this task approves this pull request, which is then merged. Agents also continue on it. It must be in the repository they work in. To remove it, clear the link.",
  label: "Link to a pull request",
  placeholder: "https://github.com/…/pull/…",
  action: "Save link"
};
function factsOf(root, saveLink) {
  let link = null;
  const links = element("div", { className: "links" });
  const columns = element("dl");
  const change = button("", () => askFor(root, { ...WORDS3, title: change.textContent, value: link }, saveLink), "change-link");
  const drawLinks = drawer(links, linksOf);
  const drawColumns = drawer(columns, columnsOf);
  const node = element("aside", { attributes: { "aria-label": "Details" } }, element("div", {}, links, change), columns);
  return {
    node,
    draw(task, isBusy) {
      link = task.pullRequest;
      drawLinks(task.pullRequest, task.conversation, task.notionUrl);
      drawColumns(task.attributes ?? []);
      change.textContent = link ? "Change pull request" : "Add a pull request";
      change.disabled = isBusy;
    }
  };
}
var linksOf = (pullRequest, conversation, notionUrl) => [
  [pullRequest, "Pull request"],
  [conversation, "Conversation"],
  [notionUrl, "Open in Notion"]
].filter(([href]) => href).map(([href, name]) => newTab(href, name, drawIcon("outside")));
var columnsOf = (attributes) => attributes.map(
  ({ name, values }) => element("div", { className: values.length === 0 ? "unset" : "" }, element("dt", { textContent: name }), drawValues(values))
);
function drawValues(values) {
  if (values.length === 0) return element("dd", { className: "quiet", textContent: "Empty" });
  const drawn = values.map(({ text, link, isTag }) => {
    if (link) return newTab(link, text);
    return element("span", { className: isTag ? "tag" : "", textContent: text });
  });
  return element("dd", {}, ...drawn);
}

// node_modules/marked/lib/marked.esm.js
function we() {
  return { async: false, breaks: false, extensions: null, gfm: true, hooks: null, pedantic: false, renderer: null, silent: false, tokenizer: null, walkTokens: null };
}
var W = we();
function ht(i2) {
  W = i2;
}
var Pe = { exec: () => null };
function me(i2) {
  let e = [];
  return (n) => {
    let t = Math.max(0, Math.min(3, n - 1)), r = e[t];
    return r || (r = i2(t), e[t] = r), r;
  };
}
var Kt = /(^|[^\[])\^/g;
function x(i2, e = "") {
  let n = typeof i2 == "string" ? i2 : i2.source, t = { replace: (r, s) => {
    let o = typeof s == "string" ? s : s.source;
    return o = o.replace(Kt, "$1"), n = n.replace(r, o), t;
  }, getRegex: () => new RegExp(n, e) };
  return t;
}
var gt = ((i2 = "") => {
  try {
    return !!new RegExp("(?<=1)(?<!1)" + i2);
  } catch {
    return false;
  }
})();
var Xt = /(?!-[ \t])(?:\|[ \t]*)?:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*(?:\|[ \t]*)?/;
var Vt = x(/^ *([^\n ][^\n]*)\n {0,3}(delimiter)/).replace("delimiter", Xt).getRegex();
var ft = /\[[\t\fxX\p{Z}]\]/u;
var Yt = { codeRemoveIndent: /^(?: {0,3}\t| {1,4})/gm, codeTrailingBlankLine: /\n[ \t]+$/, listInterruptsParagraph: /^ {0,3}(?:[*+-]|0{0,8}1[.)])[ \t]+[^ \t\n]/, indentCodeCompensation: /^( {1,3})(?:`{3}|~{3})/, beginningSpace: /^[ \t]{1,3}/, endingHash: /#$/, startingSpaceChar: /^ /, endingSpaceChar: / $/, endingSpaceTabChar: /[ \t]$/, nonSpaceChar: /[^ ]/, newLineCharGlobal: /\n/g, tabCharGlobal: /\t/g, leadingSpaceTab: /^[ \t]+/, leadingSpaceTabGlobal: /^[ \t]+/gm, multipleSpaceGlobal: /\s+/g, multipleSpaceTabGlobal: /[ \t\r\n]+/g, blankLine: /^[ \t]*$/, doubleBlankLine: /\n[ \t]*\n[ \t]*$/, textIndentedContinuation: /^(?:\n(?: {4}| {0,3}\t)[ \t]*[^ \t\n][^\n]*)+/, blockquoteStart: /^ {0,3}>/, blockquoteSetextReplace: /\n {0,3}((?:=+|-+)[ \t]*)(?=\n|$)/g, blockquoteSetextReplace2: /^ {0,3}>[ \t]?/gm, blockquoteMarkerWhitespace: /^( {0,3}>)(\t[ \t]*)/gm, blockquoteFenceOpen: /^ {0,3}(`{3,}(?=[^`]*$)|~{3,})/, blockquoteFenceClose: /^ {0,3}(`{3,}|~{3,})[ \t]*$/, blockquoteListItemStart: /^ {0,3}(?:[*+-]|\d{1,9}[.)])(?:[ \t]|$)/, nestedBlockMarker: /^ {0,3}(?:(?:[*+-]|\d{1,9}[.)])(?: |$)|> ?)/, onlyMarkers: /^[-*+>\d.) \t]*[-*+>.)][ \t]*$/, listSetextUnderline: /^ {0,3}(?:=+|-+)[ \t]*$/, setextContinuationIndent: /\n[ \t]+/g, listReplaceNesting: /^ {1,4}(?=( {4})*[^ ])/g, listIsTask: x(/^marker[ \t]+\S/, "u").replace("marker", ft).getRegex(), listReplaceTask: x(/^marker[ \t]+/, "u").replace("marker", ft).getRegex(), listTaskCheckbox: ft, anyLine: /\n.*\n/, hrefBrackets: /^<([^\n]*)>$/, tableHeader: x(/^header(?:\n|$)/).replace("header", Vt).getRegex(), tableDelimiter: /[:|]/, tableDelimiterRow: x(/^(?=[- \t]*[:|])[ \t]*delimiter$/).replace("delimiter", Xt).getRegex(), tableContent: /[^ \t\r\n]/, tableRowBlankLine: /\n[ \t]*$/, tableAlignChars: /^\||\|[ \t]*$/g, tableAlignRight: /^[ \t]*-+:[ \t]*$/, tableAlignCenter: /^[ \t]*:-+:[ \t]*$/, tableAlignLeft: /^[ \t]*:-+[ \t]*$/, startATag: /^<a /i, endATag: /^<\/a>/i, startPreScriptTag: /^<(pre|code|kbd|script)(\s|>)/i, endPreScriptTag: /^<\/(pre|code|kbd|script)(\s|>)/i, startAngleBracket: /^</, endAngleBracket: />$/, pedanticHrefTitle: /^([^'"]*[^\s])\s+(['"])(.*)\2/, unicodeAlphaNumeric: /[\p{L}\p{N}\p{M}\p{Cf}]/u, backtickRunOrEscape: /`+|\\([\p{P}\p{S}])/gu, numericCharacterReference: /&#(?:(\d{1,7})|[Xx]([A-Fa-f0-9]{1,6}));/, numericCharacterReferenceOrAmpersand: /&#(?:(\d{1,7})|[Xx]([A-Fa-f0-9]{1,6}));|&(?!(#\d{1,7}|#[Xx][a-fA-F0-9]{1,6}|\w+);)/g, escapeTest: /[&<>"']/, escapeReplace: /[&<>"']/g, escapeTestNoEncode: /[<>"']|&(?!(#\d{1,7}|#[Xx][a-fA-F0-9]{1,6}|\w+);)/, escapeReplaceNoEncode: /[<>"']|&(?!(#\d{1,7}|#[Xx][a-fA-F0-9]{1,6}|\w+);)/g, caret: Kt, percentDecode: /%25/g, unchangedUrl: /^[\w\-.!~*'();/?:@&=+$,#%]*$/, findPipe: /\|/g, splitPipe: / \|/, slashPipe: /\\\|/g, carriageReturn: /\r\n|\r/g, spaceLine: /^ +$/gm, notSpaceStart: /^\S*/, endingNewline: /\n$/, listItemRegex: (i2) => new RegExp(`^( {0,3}${i2})((?:[	 ][^\\n]*)?(?:\\n|$))`), nextBulletRegex: me((i2) => new RegExp(`^ {0,${i2}}(?:[*+-]|\\d{1,9}[.)])((?:[ 	][^\\n]*)?(?:\\n|$))`)), hrRegex: me((i2) => new RegExp(`^ {0,${i2}}((?:-[ 	]*){3,}|(?:_[ 	]*){3,}|(?:\\*[ 	]*){3,})(?:\\n+|$)`)), fencesBeginRegex: me((i2) => new RegExp(`^ {0,${i2}}(?:\`{3,}(?=[^\`\\n]*(?:\\n|$))|~~~)`)), headingBeginRegex: me((i2) => new RegExp(`^ {0,${i2}}#{1,6}(?:[ \\t\\n]|$)`)), pedanticHeadingBeginRegex: me((i2) => new RegExp(`^ {0,${i2}}#`)), htmlBeginRegex: me((i2) => new RegExp(`^ {0,${i2}}(?:</?(?:${mt})(?:[ \\t]+|\\n|$|/?>)|<(?:(?:script|pre|style|textarea)(?:[\\s>]|$)|!--)|<\\?|<![A-Za-z]|<!\\[CDATA\\[)`, "i")), blockquoteBeginRegex: me((i2) => new RegExp(`^ {0,${i2}}>`)), nestedContainerMarkers: /^(?: {0,3}(?:(?:[*+-]|\d{1,9}[.)])[ \t]+|>[ \t]?))+/, nestedListMarkerSpace: /^([*+-]|\d{1,9}[.)])[ \t]+/, listTextInterrupt: /^(?:[><]|#{1,6}(?:[ \t]|$)|```|~~~|(?:[*+-]|\d{1,9}[.)])(?:[ \t]|$)|(?:=+|-+)[ \t]*$|(?:[-*_][ \t]*){3,}$)|\|/, orderedListText: /^ {0,3}\d{1,9}[.)][ \t]+[^ \t\n]/ };
var Kn = /^(?:[ \t]*(?:\n|$))+/;
var Xn = /^((?: {4}| {0,3}\t)[^\n]+(?:\n(?:[ \t]*(?:\n|$))*)?)+/;
var Vn = /^ {0,3}(`{3,}(?=[^`\n]*(?:\n|$))|~{3,})([^\n]*)(?:\n|$)(?:|([\s\S]*?)(?:\n|$))(?: {0,3}(?:(?=`)\1`*|(?=~)\1~*)[ \t]*(?=\n|$)|$)/;
var Ze = /^ {0,3}((?:-[\t ]*){3,}|(?:_[ \t]*){3,}|(?:\*[ \t]*){3,})(?:\n+|$)/;
var Yn = /^ {0,3}(#{1,6})(?=[ \t\n]|$)([^\n]*)(?:\n+|$)/;
var pe = / {0,3}#{1,6}(?:[ \t\n]|$)/;
var Jt = / {0,3}(?:[*+-]|\d{1,9}[.)])/;
var mt = "address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|meta|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|track|ul";
var xt = x(" {0,3}(?:</?(?:tag)(?:[ \\t]+|\\n|/?>)|<(?:(?:script|pre|style|textarea)(?:[\\s>]|$)|!--)|<\\?|<![A-Za-z]|<!\\[CDATA\\[)").replace("tag", mt).getRegex();
var en = /^(?!bull |blockCode|fences|blockquote|heading|html)((?:lineChar|\n(?![ \t]*\n|listInterrupt|fences|blockquote|heading|hr|html))+?)\n {0,3}(=+|-+)[ \t]*(?:\n+|$)/;
var Se = (i2, e, n = Yt.listInterruptsParagraph) => x(i2).replace(/listInterrupt/g, n).replace(/bull/g, Jt).replace(/blockCode/g, /(?: {4}| {0,3}\t)/).replace(/fences/g, / {0,3}(?:`{3,}(?=[^`\n]*(?:\n|$))|~{3,})/).replace(/blockquote/g, / {0,3}>/).replace(/heading/g, e).replace(/hr/g, / {0,3}(?:(?:-[\t ]*){3,}|(?:_[ \t]*){3,}|(?:\*[ \t]*){3,})(?:\n+|$)/).replace(/html/g, xt).getRegex();
var Jn = Se(x(en).replace("lineChar", /[^\n]/).getRegex(), pe);
var er = /^(?!listInterrupt|fences|blockquote|heading|html)((?:[^\n]|\n(?![ \t]*\n|listInterrupt|fences|blockquote|heading|hr|html))+?)\n {0,3}(=+|-+)[ \t]*(?:\n+|$)/;
var tr = /^(?:bull |blockCode)/;
var nr = /^(?:[ \t]*(?:\n|$)|listInterrupt|fences|blockquote|heading|hr|html)/;
var rr = /\n(?:[ \t]*\n|listInterrupt|fences|blockquote|heading|hr|html)/;
var w = { ...Yt, lheadingStartBlocker: Se(tr, pe), lheadingLineInterrupt: Se(nr, pe), lheadingContInterrupt: Se(rr, pe) };
var tn = /^([^\n]+(?:\n(?!hr|heading|lheading|blockquote|fences|list|html|table|[ \t]+\n)[^\n]+)*)/;
var sr = /^[^\n]+/;
var bt = /(?!\s*\])(?:\\[\s\S]|[^\[\]\\\n]|\n(?![ \t]*\n))+/;
var ir = x(/^ {0,3}\[(label)\]:[ \t]*(?:\n[ \t]*)?([^<\x00-\x20\x7f][^\x00-\x20\x7f]*|<(?:\\.|[^\n<>\\])*>)(?:(?:[ \t]+(?:\n[ \t]*)?|[ \t]*\n[ \t]*)(title))?[ \t]*(?:\n+|$)/).replace("label", bt).replace("title", /(?:"(?:\\[^\n]|\\(?=\n)|[^"\\\n]|\n(?![ \t]*\n))*"|'(?:\\[^\n]|\\(?=\n)|[^'\\\n]|\n(?![ \t]*\n))*'|\((?:\\[^\n]|\\(?=\n)|[^()\\\n]|\n(?![ \t]*\n))*\))/).getRegex();
var or = x(/^(bull)([ \t][^\n]*?)?(?:\n|$)/).replace(/bull/g, Jt).getRegex();
var Rt = /<!--(?:-?>|[\s\S]*?(?:-->|$))/;
var nn = /[ \t]+[a-zA-Z:_][\w.:-]*(?:[ \t]*=[ \t]*"[^"\n]*"|[ \t]*=[ \t]*'[^'\n]*'|[ \t]*=[ \t]*[^\s"'=<>`]+)?/;
var ar = x("^ {0,3}(?:<(script|pre|style|textarea)(?:[\\s>]|$)[\\s\\S]*?(?:</(?:script|pre|style|textarea)>[^\\n]*\\n*|$)|comment[^\\n]*(\\n+|$)|<(?=\\?)[\\s\\S]*?(?:\\?>[^\\n]*\\n*|$)|<![A-Z][\\s\\S]*?(?:>[^\\n]*\\n*|$)|<!\\[CDATA\\[[\\s\\S]*?(?:\\]\\]>[^\\n]*\\n*|$)|</?(tag)(?:[ \\t]+|\\n|/?>|$)[\\s\\S]*?(?:(?:\\n[ 	]*)+\\n|$)|<(?!(?:script|pre|style|textarea)(?![a-z0-9-]))([a-z][a-z0-9-]*)(?:attribute)*?[ \\t]*/?>(?=[ \\t]*(?:\\n|$))[\\s\\S]*?(?:(?:\\n[ 	]*)+\\n|$)|</[a-z][a-z0-9-]*[ \\t]*>(?=[ \\t]*(?:\\n|$))[\\s\\S]*?(?:(?:\\n[ 	]*)+\\n|$))", "i").replace("comment", Rt).replace("tag", mt).replace("attribute", nn).getRegex();
var Ue = (i2, e = pe, n = false) => x(tn).replace("hr", Ze).replace("heading", e).replace("|lheading", "").replace(n ? "table" : "|table", n ? w.tableHeader : "").replace("blockquote", " {0,3}>").replace("fences", " {0,3}(?:`{3,}(?=[^`\\n]*(?:\\n|$))|~~~)[^\\n]*(?:\\n|$)").replace("list", i2).replace("html", xt).getRegex();
var rn = Ue(w.listInterruptsParagraph);
var sn = Ue(w.listInterruptsParagraph, pe, true);
function on(i2) {
  return i2 === sn ? rn : i2;
}
var Ot = / {0,3}(?:[*+-]|\d{1,9}[.)])(?:[ \t]|\n|$)/;
var lr = Ue(Ot);
var Ut = / {0,3}> ?(?:(?!blank)(paragraph)|[^\n]*)(?:\n|$)/;
var an = (i2) => x(/^(first)(?:next)*/).replace("first", x(Ut).replace("blank", /[ \t]*(?:\n|$)| {4}/).getRegex()).replace("next", x(Ut).replace("blank", /[ \t]*(?:\n|$)/).getRegex()).replace(/paragraph/g, i2).getRegex();
var ur = an(lr);
var Tt = { blockquote: ur, code: Xn, def: ir, fences: Vn, heading: Yn, hr: Ze, html: ar, lheading: Jn, lheadingAfterDef: Se(er, pe), list: or, newline: Kn, paragraph: rn, table: Pe, text: sr };
var cr = x(/ {0,3}<(?:(?!(?:script|pre|style|textarea)(?![a-z0-9-]))[a-z][a-z0-9-]*(?:attribute)*?[ \t]*\/?|\/[a-z][a-z0-9-]*[ \t]*)>[ \t]*(?:\n|$)/, "i").replace("attribute", nn).getRegex();
var pr = x(/^header(?:\n((?:(?![ \t]*\n|hr|heading|blockquote|code|fences|list|html|tagLine)[^\n]*(?:\n|$))*)\n*|$)/, "i").replace("header", Vt).replace("hr", Ze).replace("heading", pe).replace("blockquote", " {0,3}>").replace("code", "(?: {4}| {0,3}	)[^\\n]").replace("fences", " {0,3}(?:`{3,}(?=[^`\\n]*(?:\\n|$))|~~~)[^\\n]*(?:\\n|$)").replace("list", Ot).replace("html", xt).replace("tagLine", cr).getRegex();
var dr = { ...Tt, table: pr, paragraph: sn };
var ln = / {0,3}#{1,6}(?:\s|$)/;
var hr = Se(x(en).replace("lineChar", /./).getRegex(), ln, /bull /);
var fr = { ...Tt, blockquote: an(Ue(Ot, ln)), html: x(`^ *(?:comment(?: *\\n|\\s*$)|<(tag)[\\s\\S]+?</\\1>(?: *\\n{2,}|\\s*$)|<tag(?:"[^"]*"|'[^']*'|\\s[^'"/>\\s]*)*?/?>(?: *\\n{2,}|\\s*$))`).replace("comment", Rt).replace(/tag/g, "(?!(?:a|em|strong|small|s|cite|q|dfn|abbr|data|time|code|var|samp|kbd|sub|sup|i|b|u|mark|ruby|rt|rp|bdi|bdo|span|br|wbr|ins|del|img)\\b)\\w+(?!:|[^\\w\\s@]*@)\\b").getRegex(), def: /^ *\[([^\]]+)\]: *<?([^\s>]+)>?(?: +(["(][^\n]+[")]))? *(?:\n+|$)/, heading: /^(#{1,6})(.*)(?:\n+|$)/, fences: Pe, lheading: /^(.+?)\n {0,3}(=+|-+) *(?:\n+|$)/, paragraph: x(tn).replace("hr", Ze).replace("heading", ` *#{1,6} *[^
]`).replace("|table", "").replace("blockquote", " {0,3}>").replace("|fences", "").replace("|list", "").replace("|html", "").replace("lheading", hr).getRegex() };
var gr = /^\\([!"#$%&'()*+,\-./:;<=>?@\[\]\\^_`{|}~])/;
var kr = /^(`+)([^`]|[^`][\s\S]*?[^`])\1(?!`)/;
var un = /^( {2,}|\\)\n(?![ \t\n]*$)[ \t]*/;
var mr = /^(`+|[^`])(?:(?= {2,}\n)|[\s\S]*?(?:(?=[\\<!\[`*_]|\b_|$)|[^ ](?= {2,}\n)))/;
var le = /[\p{P}\p{S}]/u;
var ye = /[\s\p{P}\p{S}]/u;
var Ce = /[^\s\p{P}\p{S}]/u;
var xr = x(/^((?![*_])punctSpace)/, "u").replace(/punctSpace/g, ye).getRegex();
var br = /[\p{Pi}\p{Ps}"']/u;
var cn = /(?!~)[\p{P}\p{S}]/u;
var Rr = /(?!~)[\s\p{P}\p{S}]/u;
var Or = /(?:[^\s\p{P}\p{S}]|~)/u;
var Tr = x(/link|precode-code|html/, "g").replace("link", /\[(?:[^\[\]`]|(?<a>`+)[^`]+\k<a>(?!`))*?\]\((?:\\[\s\S]|[^\\\(\)]|\((?:\\[\s\S]|[^\\\(\)])*\))*\)/).replace("precode-", gt ? "(?<!`)()" : "(^^|[^`])").replace("code", /(?<b>`+)[^`]+\k<b>(?!`)/).replace("html", /<(?! )(?:[^<>]*?>|(?=[^<>]*<))/).getRegex();
var pn = /^(?:\*+(?:((?!\*)punct)|([^\s*]))?)|^_+(?:((?!_)punct)|([^\s_]))?/;
var wr = x(pn, "u").replace(/punct/g, le).getRegex();
var Pr = x(pn, "u").replace(/punct/g, cn).getRegex();
var Sr = /^(?:\*+(?:((?!\*)(?!openQuote)punct)|([^\s*]))?)|^_+(?:((?!_)(?!openQuote)punct)|([^\s_]))?/;
var yr = x(Sr, "u").replace(/openQuote/g, br).replace(/punct/g, le).getRegex();
var dn = "^[^_*]*?__[^_*]*?\\*[^_*]*?(?=__)|[^*]+(?=[^*])|(?!\\*)punct(\\*+)(?=[\\s]|$)|notPunctSpace(\\*+)(?!\\*)(?=punctSpace|$)|(?!\\*)punctSpace(\\*+)(?=notPunctSpace)|[\\s](\\*+)(?!\\*)(?=punct)|(?!\\*)punct(\\*+)(?!\\*)(?=punct)|notPunctSpace(\\*+)(?=notPunctSpace)";
var Cr = x(dn, "gu").replace(/notPunctSpace/g, Ce).replace(/punctSpace/g, ye).replace(/punct/g, le).getRegex();
var Ir = x(dn, "gu").replace(/\(\?=\[\\s\]\|\$\)/g, "(?=~*(?:[\\s]|$))").replace(/\(\?=punctSpace\|\$\)/g, "(?=~*(?:punctSpace|$))").replace(/\(\?=notPunctSpace\)/g, `(?=~*${Ce.source})`).replace(/\(\?=punct\)/g, "(?=~*punct)").replace(/notPunctSpace/g, Or).replace(/punctSpace/g, Rr).replace(/punct/g, cn).getRegex();
var Lr = "^[^_*]*?__[^_*]*?\\*[^_*]*?(?=__)|[^*]+(?=[^*])|(?!\\*)punct(\\*+)(?=[\\s]|$)|notPunctSpace(\\*+)(?!\\*)(?=punctSpace|$)|(?!\\*)[\\s](\\*+)(?=notPunctSpace)|[\\s](\\*+)(?!\\*)(?=punct)|(?!\\*)punct(\\*+)(?!\\*)(?=punct)|(?:(?!\\*)punct|notPunctSpace)(\\*+)(?!\\*)(?=notPunctSpace)";
var _r = x(Lr, "gu").replace(/notPunctSpace/g, Ce).replace(/punctSpace/g, ye).replace(/punct/g, le).getRegex();
var Ar = x("^[^_*]*?\\*\\*[^_*]*?_[^_*]*?(?=\\*\\*)|[^_]+(?=[^_])|(?!_)punct(_+)(?=[\\s]|$)|notPunctSpace(_+)(?!_)(?=punctSpace|$)|(?!_)punctSpace(_+)(?=notPunctSpace)|[\\s](_+)(?!_)(?=punct)|(?!_)punct(_+)(?!_)(?=punct)", "gu").replace(/notPunctSpace/g, Ce).replace(/punctSpace/g, ye).replace(/punct/g, le).getRegex();
var Er = "^[^_*]*?\\*\\*[^_*]*?_[^_*]*?(?=\\*\\*)|[^_]+(?=[^_])|(?!_)punct(_+)(?=[\\s]|$)|notPunctSpace(_+)(?!_)(?=punctSpace|$)|(?!_)[\\s](_+)(?=notPunctSpace)|[\\s](_+)(?!_)(?=punct)|(?!_)punct(_+)(?!_)(?=punct)|(?:(?!_)punct|notPunctSpace)(_+)(?!_)(?=notPunctSpace)";
var $r = x(Er, "gu").replace(/notPunctSpace/g, Ce).replace(/punctSpace/g, ye).replace(/punct/g, le).getRegex();
var Mr = x(/^~~?(?:((?!~)punct)|[^\s~])/, "u").replace(/punct/g, le).getRegex();
var Br = "^[^~]+(?=[^~])|(?!~)punct(~~?)(?=[\\s]|$)|notPunctSpace(~~?)(?!~)(?=punctSpace|$)|(?!~)punctSpace(~~?)(?=notPunctSpace)|[\\s](~~?)(?!~)(?=punct)|(?!~)punct(~~?)(?!~)(?=punct)|notPunctSpace(~~?)(?=notPunctSpace)";
var Hr = x(Br, "gu").replace(/notPunctSpace/g, Ce).replace(/punctSpace/g, ye).replace(/punct/g, le).getRegex();
var Dr = /\\([!"#$%&'()*+,\-./:;<=>?@\[\]\\^_`{|}~])/g;
var zr = x(/(`+)(?:[^`]|[^`][\s\S]*?[^`])\1(?!`)|`+|\\(punct)/, "gu").replace(/punct/g, le).getRegex();
var qr = x(/^<(scheme:[^ \x00-\x1f<>]*|email)>/).replace("scheme", /[a-zA-Z][a-zA-Z0-9+.-]{1,31}/).replace("email", /[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+(@)[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+(?![-_])/).getRegex();
var Fr = x(Rt).replace("(?:-->|$)", "-->").getRegex();
var jr = x("^comment|^</[a-zA-Z][a-zA-Z0-9-]*\\s*>|^<[a-zA-Z][a-zA-Z0-9-]*(?:attribute)*?\\s*/?>|^<\\?[\\s\\S]*?\\?>|^<![a-zA-Z][\\s\\S]*?>|^<!\\[CDATA\\[[\\s\\S]*?\\]\\]>").replace("comment", Fr).replace("attribute", /\s+[a-zA-Z:_][\w.:-]*(?:\s*=\s*"[^"]*"|\s*=\s*'[^']*'|\s*=\s*[^\s"'=<>`]+)?/).getRegex();
var hn = /\[(?:\\[\s\S]|[^\[\]\\])*\]/;
var Ge = x(/(?:\[(?:brackets|\\[\s\S]|[^\[\]\\])*\]|\\[\s\S]|`+(?!`)[^`]*?`+(?!`)|``+(?=\])|[^\[\]\\`])*?/).replace("brackets", hn).getRegex();
var Qe = /\\[^ \t\n\x00-\x1f]|\\(?=[ \t\n])|[^ \t\n\x00-\x1f\\()]/;
var Nr = x(/\((?:char)*\)/).replace("char", Qe).getRegex();
var vr = x(/\((?:char|p1)*\)/).replace("char", Qe).replace("p1", Nr).getRegex();
var Wr = x(/\((?:char|p2)*\)/).replace("char", Qe).replace("p2", vr).getRegex();
var Gr = x(/(?!<)(?:char|p3)+/).replace("char", Qe).replace("p3", Wr).getRegex();
var Zr = x(/^!?\[(label)\]\([ \t\n]*(href)(?:(?:[ \t]+(?:\n[ \t]*)?|\n[ \t]*)(title))?[ \t\n]*\)/).replace("label", Ge).replace("href", x(/<(?:\\.|[^\n<>\\])*>|bareHref|(?=\))/).replace("bareHref", Gr).getRegex()).replace("title", /"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|\((?:\\[\s\S]|[^()\\])*\)/).getRegex();
var Ur = x(/^!?\[(label)\]\[(ref)\]/).replace("label", Ge).replace("ref", bt).getRegex();
var Qr = x(/^!?\[(ref)\](?:\[\])?/).replace("ref", bt).getRegex();
var Qt = /(?!\s*\])(?:\\[\s\S]|[^\[\]\\]){1,999}/;
var Kr = x(/(?:[^\[\]\\`]*(?:\[(?:brackets|\\[\s\S]|[^\[\]\\])*\]|\\[\s\S]|`+(?!`)[^`]*?`+(?!`)|``+(?=\]))){0,999}?[^\[\]\\`]*?/).replace("brackets", hn).getRegex();
var Xr = x("reflink|nolink(?!\\()", "g").replace("reflink", x(/^!?\[(label)\]\[(ref)\]/).replace("label", Kr).replace("ref", Qt).getRegex()).replace("nolink", x(/^!?\[(ref)\](?:\[\])?/).replace("ref", Qt).getRegex()).getRegex();
var wt = /[hH][tT][tT][pP][sS]?|[fF][tT][pP]/;
var Vr = /(?:[\w-]|\\[-_])/;
var Yr = /\\?\.(?=[a-zA-Z0-9])/;
var Pt = x(/(?:char+dot)+char*[a-zA-Z0-9](?!char|dot)/).replace(/char/g, Vr).replace(/dot/g, Yr).getRegex();
var Jr = x(/(?:[A-Za-z0-9._+-]|\\[._+-])+(@)domain/).replace("domain", Pt).getRegex();
var es = x(/(?:mailto:email|xmpp:email(?:\/[A-Za-z0-9@.]+)?)/).replace(/email/g, /(?:[A-Za-z0-9._+-]|\\[._+-])+@domain/).replace(/domain/g, Pt).getRegex();
var St = { anyPunctuation: Dr, anyPunctuationOutsideCode: zr, autolink: qr, blockSkip: Tr, br: un, code: kr, del: Pe, delLDelim: Pe, delRDelim: Pe, emStrongLDelim: wr, emStrongRDelimAst: Cr, emStrongRDelimUnd: Ar, escape: gr, link: Zr, nolink: Qr, punctuation: xr, reflink: Ur, reflinkSearch: Xr, tag: jr, text: mr, url: Pe };
var ts = { ...St, emStrongLDelim: yr, emStrongRDelimAst: _r, emStrongRDelimUnd: $r, link: x(/^!?\[(label)\]\((.*?)\)/).replace("label", Ge).getRegex(), reflink: x(/^!?\[(label)\]\s*\[([^\]]*)\]/).replace("label", Ge).getRegex() };
var ns = /(?:[\w-]+\.){0,10}?[a-zA-Z0-9-]*_(?:[\w-]*\.[\w-]+|[\w-]+|(?=[^\s<]))(?!\.?[\w-])/;
function fn(i2) {
  return x(/^(?:emailHead[^a-zA-Z0-9](?=emailProtocol)|(`+|~+|[^`~])(?:(?=[`~])|(?= {2,}\n)|emailAhead[\s\S]*?(?:(?=[\\<!\[`*~_]|\b_|protocolStart(?:protocol):\/\/|wwwStart|$)|[^ ](?= {2,}\n)|[^a-zA-Z0-9](?=emailProtocol)emailTail)))/).replace("emailHead", i2 ? /[A-Za-z0-9.+-]+(?=@)|/ : "").replace("emailAhead", i2 ? /(?=[a-zA-Z0-9.!#$%&'*+\/=?_`{\|}~-]+@)|/ : "").replace("emailTail", i2 ? /|[^a-zA-Z0-9.!#$%&'*+\/=?_`{\|}~-](?=[a-zA-Z0-9.!#$%&'*+\/=?_`{\|}~-]+@)/ : "").replace("protocolStart", gt ? "(?<![a-zA-Z])" : "").replace("protocol", wt).replace(/emailProtocol/g, /(?:mailto|xmpp):/).replace("wwwStart", gt ? "(?<![^\\s*_~(])www\\." : "www\\.").getRegex();
}
function gn(i2) {
  return x(i2).replace(/\{2,\}/g, "*").getRegex();
}
var Ae = { ...St, emStrongRDelimAst: Ir, emStrongLDelim: Pr, delLDelim: Mr, delRDelim: Hr, url: x(/^emailProtocol|^((?:protocol):\/\/|www\.)(?!invalidDomain)(?:[a-zA-Z0-9\-]+\.?)+[^\s<]*|^email/).replace("invalidDomain", ns).replace("emailProtocol", es).replace("protocol", wt).replace("email", Jr).getRegex(), del: /^(~~?)(?=[^\s~])((?:\\[\s\S]|[^\\])*?(?:\\[\s\S]|[^\s~\\]))\1(?=[^~]|$)/, text: fn(true) };
var kn = { ...Ae, br: x(un).replace("{2,}", "*").getRegex(), text: gn(Ae.text) };
var kt = { bare: x(/(^|[^A-Za-z0-9._+\\-]|\\(?![._+-]))(?:[A-Za-z0-9._+-]|\\[._+-])+(?=@domain)/, "g").replace("domain", Pt).getRegex(), urlStart: x(/^(?:(?:protocol):\/\/|www\.[a-zA-Z0-9-]|(?:mailto|xmpp):)/).replace("protocol", wt).getRegex(), text: fn(false) };
var rs = { ...kt, text: gn(kt.text) };
function mn(i2) {
  if (i2.url === Ae.url) {
    if (i2.text === Ae.text) return kt;
    if (i2.text === kn.text) return rs;
  }
}
var de = { normal: Tt, gfm: dr, pedantic: fr };
var G = { normal: St, gfm: Ae, breaks: kn, pedantic: ts };
var ss = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
var xn = (i2) => ss[i2];
function N(i2, e) {
  if (e) {
    if (w.escapeTest.test(i2)) return i2.replace(w.escapeReplace, xn);
  } else if (w.escapeTestNoEncode.test(i2)) return i2.replace(w.escapeReplaceNoEncode, xn);
  return i2;
}
function On(i2) {
  return w.numericCharacterReference.test(i2) ? i2.replace(w.numericCharacterReferenceOrAmpersand, (e, n, t) => {
    if (n === void 0 && t === void 0) return "&amp;";
    let r = n === void 0 ? Number.parseInt(t, 16) : Number.parseInt(n, 10);
    return r === 0 || r > 1114111 || r >= 55296 && r <= 57343 ? "�" : r === 38 ? "&amp;" : String.fromCodePoint(r);
  }) : i2;
}
function yt(i2) {
  if (w.unchangedUrl.test(i2)) return i2;
  try {
    i2 = encodeURI(i2).replace(w.percentDecode, "%");
  } catch {
    return null;
  }
  return i2;
}
function is(i2) {
  let e = [], n = 0;
  for (let t = i2.indexOf("|"); t !== -1; t = i2.indexOf("|", t + 1)) {
    let r = t;
    for (; r > n && i2[r - 1] === "\\"; ) r--;
    (t - r) % 2 || (e.push(i2.slice(n, t)), n = t + 1);
  }
  return e.push(i2.slice(n)), e;
}
function Ke(i2, e) {
  let n = i2.includes("\\|"), t = n ? is(i2) : i2.split("|");
  if (w.tableContent.test(t[0]) || t.shift(), t.length > 0 && !w.tableContent.test(t[t.length - 1]) && t.pop(), e) for (t.length > e && (t.length = e); t.length < e; ) t.push("");
  for (let r = 0; r < t.length; r++) {
    let s = t[r], o = s.search(w.tableContent);
    if (o === -1) {
      t[r] = "";
      continue;
    }
    let a = s.length;
    for (; !w.tableContent.test(s[a - 1]); ) a--;
    let l = s.slice(o, a);
    t[r] = n ? l.replace(w.slashPipe, "|") : l;
  }
  return t;
}
function Y(i2, e) {
  let n = i2.length;
  for (; n > 0 && i2[n - 1] === e; ) n--;
  return i2.slice(0, n);
}
function xe(i2) {
  let e = i2.length;
  for (; e > 0; ) {
    let n = i2.charCodeAt(e - 1);
    if (n !== 32 && n !== 9 && n !== 10) break;
    e--;
  }
  return i2.slice(0, e);
}
function Ct(i2) {
  let e = i2.length;
  for (; e > 0; ) {
    let t = i2.charCodeAt(e - 1);
    if (t !== 32 && t !== 9 && t !== 10) break;
    e--;
  }
  let n = i2.indexOf(`
`, e);
  return n === -1 ? i2 : e === 0 ? "" : i2.indexOf(`
`, n + 1) === -1 ? i2 : i2.slice(0, n);
}
function Ie(i2, e = false) {
  let n = e ? w.multipleSpaceGlobal : w.multipleSpaceTabGlobal, t = i2.trim().replace(n, " ").toLowerCase();
  return t.includes("ı") ? t.split("ı").map((r) => r.toUpperCase().toLowerCase()).join("ı") : t.toUpperCase().toLowerCase();
}
function It(i2, e) {
  if (i2.indexOf(e[0]) === -1 && i2.indexOf(e[1]) === -1) return -1;
  let n = 0;
  for (let t = 0; t < i2.length; t++) if (i2[t] === "\\") t++;
  else if (i2[t] === e[0]) n++;
  else if (i2[t] === e[1] && (n--, n < 0)) return t;
  return n > 0 ? -2 : -1;
}
var os = `?!.,:*_'"~`;
function as(i2) {
  return i2 >= 48 && i2 <= 57 || i2 >= 65 && i2 <= 90 || i2 >= 97 && i2 <= 122;
}
function bn(i2, e, n, t) {
  let r = 0;
  for (let s = 0; s < e; s++) i2[s] === n ? r-- : i2[s] === t && r++;
  return r;
}
function Tn(i2) {
  let e = i2.length, n, t;
  for (; e > 0; ) {
    let r = i2[e - 1];
    if (r === ")") {
      if (n ??= bn(i2, e, "(", ")"), n <= 0) break;
      n--, e--;
    } else if (r === "]") {
      if (t ??= bn(i2, e, "[", "]"), t <= 0) break;
      t--, e--;
    } else if (r === ";") {
      let s = e - 2;
      for (; s >= 0 && as(i2.charCodeAt(s)); ) s--;
      e = s >= 0 && s < e - 2 && i2[s] === "&" ? s : e - 1;
    } else if (os.includes(r)) e--;
    else break;
  }
  return e;
}
var ue = /* @__PURE__ */ new WeakMap();
var Lt = 0;
function _t(i2) {
  let e = { "*": -1, _: -1 }, n = -1, t = i2.length;
  for (let r = 0; r < t; r++) {
    let s = i2[r];
    if (s !== "*" && s !== "_" && s !== "~") continue;
    let o = r === 0 ? `
` : i2[r - 1], a = r + 1;
    for (; a < t && i2[a] === s; ) a++;
    o !== " " && o !== "	" && o !== `
` && o !== "\r" && o !== "\f" && (s === "~" ? n = r : e[s] = r), r = a - 1;
  }
  return { maskedSrc: i2, lastPossibleEmStrongCloserIndex: e, lastPossibleDelCloserIndex: n };
}
function Rn(i2) {
  let e = { "*": [], _: [] }, n = { "*": [], _: [] }, t = i2.length;
  for (let s = 0; s < t; s++) {
    let o = i2[s];
    if (o !== "*" && o !== "_") continue;
    let a = s === 0 ? `
` : i2[s - 1], l = s + 1;
    for (; l < t && i2[l] === o; ) l++;
    a !== " " && a !== "	" && a !== `
` && a !== "\r" && a !== "\f" && (e[o].push(s), n[o].push(l - s)), s = l - 1;
  }
  let r = { "*": [], _: [] };
  for (let s of ["*", "_"]) {
    let o = n[s], a = new Array(o.length), l = 0;
    for (let c = o.length - 1; c >= 0; c--) l += o[c], a[c] = l;
    r[s] = a;
  }
  return { closerRunStarts: e, closerCharSuffix: r };
}
function wn(i2, e, n, t) {
  let r = e === void 0 ? {} : _t(e);
  n && (r.tag = n), t && (r.code = t, Lt++);
  let s = ue.get(i2);
  s ? s.push(r) : ue.set(i2, [r]);
}
function Pn(i2) {
  let e = ue.get(i2);
  e && (e.pop()?.code && Lt--, e.length === 0 && ue.delete(i2));
}
function Xe(i2, e, n) {
  let t = ue.get(i2)?.at(-1);
  return t?.maskedSrc === e ? t.lastPossibleEmStrongCloserIndex[n] : _t(e).lastPossibleEmStrongCloserIndex[n];
}
function Sn(i2, e, n, t) {
  let r = ue.get(i2)?.at(-1), s;
  r && r.maskedSrc === e ? (r.closerRunIndex || (r.closerRunIndex = Rn(e)), s = r.closerRunIndex) : s = Rn(e);
  let o = s.closerRunStarts[n], a = 0, l = o.length;
  for (; a < l; ) {
    let c = a + l >>> 1;
    o[c] < t ? a = c + 1 : l = c;
  }
  return a < o.length ? s.closerCharSuffix[n][a] : 0;
}
function Ve(i2, e) {
  let n = ue.get(i2)?.at(-1);
  return n?.maskedSrc === e ? n.lastPossibleDelCloserIndex : _t(e).lastPossibleDelCloserIndex;
}
function At(i2, e) {
  let n = ue.get(i2)?.at(-1)?.tag;
  return n && n.currentSrc === e ? n : void 0;
}
function Ee(i2, e) {
  let n = i2.lastGt ??= i2.src.lastIndexOf(">");
  if (n <= e) return false;
  let t = i2.src, r = t.charCodeAt(e + 1);
  return r === 63 ? (i2.lastPiEnd ??= t.lastIndexOf("?>")) >= e + 2 : r === 33 ? t.charCodeAt(e + 2) === 45 && t.charCodeAt(e + 3) === 45 ? (i2.lastCommentEnd ??= t.lastIndexOf("-->")) >= e + 2 : t.startsWith("<![CDATA[", e) ? (i2.lastCdataEnd ??= t.lastIndexOf("]]>")) >= e + 9 : n >= e + 3 : true;
}
function yn(i2, e) {
  if (Lt === 0) return;
  let n = ue.get(i2)?.at(-1)?.code;
  return n && n.currentSrc === e ? n : void 0;
}
function Ye(i2, e) {
  let n = e;
  for (; i2.charCodeAt(n) === 96; ) n++;
  return n - e;
}
function Je(i2, e, n) {
  for (; (e = i2.indexOf("`", e)) !== -1; ) {
    let t = Ye(i2, e);
    if (t === n) return e;
    e += t;
  }
  return -1;
}
function $e(i2, e = 0) {
  let n = e, t = "";
  for (let r of i2) if (r === "	") {
    let s = 4 - n % 4;
    t += " ".repeat(s), n += s;
  } else t += r, n++;
  return t;
}
function Et(i2, e, n) {
  let t = n.blockquoteFenceClose.exec(i2)?.[1];
  return t && t[0] === e[0] && t.length >= e.length;
}
function Cn(i2, e) {
  let n = 0, t = 0;
  for (; i2[t] === " " || i2[t] === "	"; ) {
    let r = i2[t] === "	" ? 4 - n % 4 : 1;
    if (n + r > e) return n < e ? " ".repeat(n + r - e) + i2.slice(t + 1) : i2.slice(t);
    n += r, t++;
  }
  return i2.slice(t);
}
function In(i2) {
  let e = "", n = 0;
  for (let t = 0; t < i2.length; t++) {
    let r = i2[t], s = "", o = 0, a = 0, l = 0, c = 0, d = 0;
    for (; d < r.length && l < c + 4; d++) if (r[d] === " " || r[d] === "	") l += r[d] === " " ? 1 : 4 - l % 4;
    else if (r[d] === ">" && (!e || o < n)) s += " ".repeat(l - s.length) + ">", l++, o++, a = d + 1, c = l + +(r[a] === " " || r[a] === "	");
    else break;
    o !== n && (e = "");
    let p = o ? s + " ".repeat(l - s.length) + r.slice(d) : r, f = p.slice(c);
    if (e) {
      if (!Et(f, e, w)) {
        r[a] === "	" && s.length % 4 !== 3 && (s += " ".repeat(4 - s.length % 4), a++), i2[t] = s + r.slice(a);
        continue;
      }
      e = "";
    } else {
      if (w.blockquoteListItemStart.test(f)) break;
      e = w.blockquoteFenceOpen.exec(f)?.[1] ?? "", n = o;
    }
    i2[t] = p;
  }
}
var at = G.normal.tag;
var $t = G.normal.autolink;
var Dn = G.normal.code;
var Mt = G.normal.anyPunctuationOutsideCode;
function zn(i2, e, n, t) {
  if (n === Dn) {
    let s = Ye(i2, e);
    if (!t.has(s)) {
      let o = Je(i2, e + s, s);
      if (o !== -1) return o + s - 1;
      t.add(s);
    }
    return e + s - 1;
  }
  let r = n.exec(i2.slice(e));
  return r ? e + r[0].length - 1 : e;
}
function ls(i2, e) {
  if (!i2.includes("\\") || !i2.includes("\\[") && !i2.includes("\\]")) return i2;
  let n = "", t = 0, r;
  for (let s = 0; s < i2.length; s++) {
    if (i2[s] === "\\" && i2[s + 1] !== void 0) {
      (i2[s + 1] === "[" || i2[s + 1] === "]") && (n += i2.slice(t, s) + i2[s + 1], t = s + 2), s++;
      continue;
    }
    i2[s] === "`" && (s = zn(i2, s, e.inline.code, r ??= /* @__PURE__ */ new Set()));
  }
  return t === 0 ? i2 : n + i2.slice(t);
}
function Ln(i2, e, n, t, r) {
  let s = e.href, o = e.title || null, a = ls(i2[1], r), l = i2[0].charAt(0) === "!", c = t.state.inLink, d = t.state.linkEmitted, p = t.state.inRawBlock;
  t.state.inLink = true, t.state.linkEmitted = false;
  let f, b = false, h = false;
  try {
    f = t.inlineTokens(i2[1]), b = t.state.linkEmitted, h = true;
  } finally {
    t.state.linkEmitted = d, t.state.inLink = c, (l || !h) && (t.state.inRawBlock = p);
  }
  if (!l) {
    if (b) {
      t.state.inRawBlock = p;
      return;
    }
    t.state.linkEmitted = true;
  }
  return { type: l ? "image" : "link", raw: n, href: s, title: o, text: a, tokens: f };
}
function us(i2, e, n, t) {
  let r = n.other.indentCodeCompensation.exec(i2);
  if (r === null) return e;
  let s = r[1].length;
  return e.split(`
`).map((o) => {
    let a = n.other.beginningSpace.exec(o);
    if (a === null) return o;
    let [l] = a, c = l.indexOf("	");
    if (c !== -1 && c < s) {
      if (t) return " ".repeat(4 - s) + o.slice(c + 1);
      if (i2[s] === "~") return o;
    }
    return o.slice(Math.min(l.length, s));
  }).join(`
`);
}
function et(i2, e, n) {
  return i2.includes("	") ? i2.replace(n.leadingSpaceTab, (t) => $e(t, e)) : i2;
}
function tt(i2) {
  let e = i2.indexOf(`
`);
  return e < 0 ? i2 : i2.slice(0, e);
}
function nt(i2, e, n) {
  let t = e.listTextInterrupt.exec(i2);
  return !t || n && t[0] === "|";
}
function _n(i2, e, { other: n }) {
  if (i2 === "?") return i2;
  if (i2) return Et(e, i2, n) ? "" : i2;
  let t = 0;
  for (; t < 3 && e[t] === " "; ) t++;
  return e[t] === "<" || e[t] === ">" || n.blockquoteListItemStart.test(e) ? "?" : e[t] !== "`" && e[t] !== "~" ? "" : n.blockquoteFenceOpen.exec(e)?.[1] ?? "";
}
function cs(i2, e, n, t, r) {
  let s = n.split(`
`), o = 0, a = 0;
  for (let l of i2) {
    if (!e.startsWith(l.raw, o)) return;
    let c = a, d = l.raw.split(`
`);
    if (o += l.raw.length, a += d.length - 1, l.type !== "code" || l.codeBlockStyle === "indented") continue;
    let p = d.at(-1) ? d : d.slice(0, -1), f = r.blockquoteFenceOpen.exec(p[0])?.[1], b = r.blockquoteFenceClose.exec(p.at(-1))?.[1];
    if (!f) continue;
    let h = r.indentCodeCompensation.exec(l.raw)?.[1].length ?? 0, P = s.slice(c + 1, c + p.length - (b?.[0] === f[0] && b.length >= f.length ? 1 : 0));
    if (!P.some((u) => u.includes("	"))) continue;
    let m = P.map((u) => Cn(u, t + h)).join(`
`);
    l.text = !m || m.endsWith(`
`) ? m + `
` : m;
  }
}
function An(i2, e, n) {
  let t = i2, r = 0, s = i2.startsWith(" >") ? 1 : 0, o = true, a;
  for (; !e.test(t) && (a = n.other.nestedBlockMarker.exec(t)); ) {
    let c = i2.length - t.length + a[0].search(n.other.nonSpaceChar);
    o && (r += c - s, s = c), o = i2[c] !== ">", t = t.slice(a[0].length), o || (s = i2.length - t.length);
  }
  let l = i2.search(n.other.nonSpaceChar);
  return l > 1 && i2[l] === ">" ? [t, -1] : [t, o ? r + i2.length - t.length + t.search(n.other.nonSpaceChar) - s : r];
}
function En(i2, e) {
  return e.orderedListText.test(i2) && !e.listInterruptsParagraph.test(i2);
}
function ps(i2, e, n) {
  let t = "", r;
  for (; r = n.other.nestedListMarkerSpace.exec(i2); ) {
    let s = $e(r[0], e);
    if (t += s, e += s.length, i2 = i2.slice(r[0].length), s.length - r[1].length > 4) break;
  }
  return t + i2;
}
function $n(i2, e, n, t, r) {
  if (!e.includes("<")) return false;
  let s = t.inline.tag === at, o = t.inline.autolink === $t, a = s || o ? At(r, i2) ?? { src: i2, currentSrc: i2 } : void 0, l = a ? a.src.length - i2.length : 0, c = a ? a.lastGt ??= a.src.lastIndexOf(">") : 0;
  if (s && o && c <= l + n) return false;
  let d;
  for (let p = 0; p < e.length; p++) {
    if (e[p] === "\\") {
      p++;
      continue;
    }
    if (e[p] === "`") {
      p = zn(e, p, t.inline.code, d ??= /* @__PURE__ */ new Set());
      continue;
    }
    if (e[p] !== "<") continue;
    let f = l + n + p;
    if (s && o && c <= f) return false;
    let b = i2.slice(n + p), h = (!s || Ee(a, f) ? t.inline.tag.exec(b) : null) || (!o || c > f ? t.inline.autolink.exec(b) : null);
    if (h) {
      if (h[0].length > e.length - p) return true;
      p += h[0].length - 1;
    }
  }
  return false;
}
function it(i2) {
  if (!i2) return false;
  let e = i2.length - 1;
  for (; e >= 0 && i2[e].type === "space"; ) {
    if (i2[e].raw.includes(`
`)) return false;
    e--;
  }
  let n = i2[e];
  return !n || n.raw.endsWith(`
`) ? false : n.type === "paragraph" || n.type === "text" || n.type === "def" ? true : n.type === "list" ? it(n.items.at(-1)?.tokens) : n.type === "blockquote" ? it(n.tokens) : false;
}
var Mn = /* @__PURE__ */ new WeakMap();
function Bn(i2, e) {
  if (i2.ahead && (i2.ahead.left -= e) < 0) throw new Error();
}
function ds(i2, e, n, t) {
  let { state: r, inlineQueue: s, tokens: o } = i2, { links: a } = o;
  n.left -= e.length, n.depth++, i2.state = { ...r, top: false, lineColumn: t, ahead: n }, i2.inlineQueue = [], o.links = /* @__PURE__ */ Object.create(null);
  try {
    return it(i2.blockTokens(e, []));
  } catch {
    return true;
  } finally {
    i2.state = r, i2.inlineQueue = s, o.links = a, n.depth--;
  }
}
function Hn(i2, e) {
  return i2.includes("	") && i2.split(`
`).some((n) => e.tableDelimiterRow.test(n.trimStart().replace(e.nestedContainerMarkers, "")));
}
function rt(i2, e) {
  return e?.lineColumn?.(i2.length - i2.indexOf(`
`) - 1) === -1;
}
function st(i2, e) {
  if (!i2 || !e.other.tableDelimiter.test(i2[2])) return;
  let n = Ke(i2[1]), t = Ke(i2[2]);
  if (n.length === t.length) return [n, t];
}
var hs = /* @__PURE__ */ new Set(["code", "heading", "hr", "html", "table"]);
var z = class i {
  options;
  rules;
  lexer;
  constructor(e) {
    this.options = e || W;
  }
  space(e) {
    let n = this.rules.block.newline.exec(e);
    if (n && n[0].length > 0) return { type: "space", raw: n[0] };
  }
  code(e) {
    let n = this.lexer?.state.lastToken?.type;
    if (!this.options.pedantic && (n === "def" || this.options.gfm && (n === "paragraph" || n === "text"))) return;
    let t = this.rules.block.code.exec(e);
    if (t) {
      let r = this.options.pedantic ? t[0] : Ct(t[0]).replace(this.rules.other.codeTrailingBlankLine, ""), s = r.replace(this.rules.other.codeRemoveIndent, "");
      return { type: "code", raw: r, codeBlockStyle: "indented", text: s };
    }
  }
  fences(e) {
    let n = this.rules.block.fences.exec(e);
    if (n) {
      let t = n[0], r = us(t, n[3] || "", this.rules, this.lexer.state.top && !this.lexer.state.inBlockquote);
      n[3] !== void 0 && (r === "" || r.endsWith(`
`)) && (r += `
`);
      let s = n[2];
      if (s) {
        let o = 0, a = s.length;
        for (; o < a && (s[o] === " " || s[o] === "	"); ) o++;
        for (; a > o && (s[a - 1] === " " || s[a - 1] === "	"); ) a--;
        s = s.slice(o, a).replace(this.rules.inline.anyPunctuation, "$1");
      }
      return { type: "code", raw: t, lang: s, text: r };
    }
  }
  heading(e) {
    let n = this.rules.block.heading.exec(e);
    if (n) {
      let t;
      if (this.options.pedantic) t = n[2].trim(), this.rules.other.endingHash.test(t) && (t = Y(t, "#").trim());
      else {
        if (t = xe(n[2]), this.rules.other.endingHash.test(t)) {
          let r = Y(t, "#");
          (!r || this.rules.other.endingSpaceTabChar.test(r)) && (t = xe(r));
        }
        t = t.replace(this.rules.other.leadingSpaceTab, "");
      }
      return { type: "heading", raw: Y(n[0], `
`), depth: n[1].length, text: t, tokens: this.lexer.inline(t) };
    }
  }
  hr(e) {
    let n = this.rules.block.hr.exec(e);
    if (n) return { type: "hr", raw: Y(n[0], `
`) };
  }
  blockquote(e) {
    let n = this.rules.block.blockquote.exec(e);
    if (n) {
      let t = Y(n[0], `
`).split(`
`), r = t.length, s = [], o = [], { pedantic: a, gfm: l } = this.options, c = l && !a, { state: d } = this.lexer, { other: p } = this.rules, { top: f, lineColumn: b, inBlockquote: h, lastToken: P } = d, m = n[0].includes("	"), u = b && m ? /* @__PURE__ */ new Map() : void 0, k = 0, S = 0, y = 0, L, O = "";
      Bn(d, n[0].length), d.inBlockquote = true, d.lineColumn = u && ((g) => u.get(k - 1 - g) ?? 0);
      try {
        for (; S < r; ) {
          let g = L ? r : S;
          for (; g < r && !p.blockquoteStart.test(t[g]) && !(g > S && c && p.tableDelimiterRow.test(t[g])); ) g++;
          for (; g < r && p.blockquoteStart.test(t[g]); ) g++;
          let _ = t.slice(S, g);
          m && !L && f && !h && In(_);
          let T = y;
          for (let I = 0; I < _.length; I++) {
            let E = _[I];
            if (E[0] === ">" || p.blockquoteStart.test(E)) {
              let Z = E.indexOf(">") + 1;
              E = E.slice(Z);
              let ee = E[0] === " " || E[0] === "	";
              if (m) {
                let A = (b?.(e.length - T) ?? 0) + Z;
                E[0] === "	" && L?.type !== "blockquote" && (E = et(E, A, p)), u?.set(k, A + Number(ee));
              }
              ee && (E = E.slice(1));
            } else !L && I && p.listSetextUnderline.test(E) ? E = "    " + E.trimStart() : L?.type === "list" && c && p.tableDelimiterRow.test(E) && (E = E.trimStart());
            T += t[S + I].length + 1, k += E.length + 1, _[I] = E;
          }
          let R = _.join(`
`);
          if (L) {
            let I = L.raw + O, E = I + `
` + R;
            d.lastToken = o.at(-1), d.top = f;
            let Z = this[L.type](E);
            o.push(Z);
            let ee = Z.raw.slice(I.length).split(`
`).length - 1;
            if (L.type === "blockquote") {
              E.slice(Z.raw.length) === `
` && (ee = _.length);
              let A = s.pop();
              s.push(A.slice(0, Math.max(0, A.length - O.length - L.text.length)) + Z.text);
            }
            for (let A = 0; A < ee; A++) {
              let ie = t[S++];
              y += ie.length + 1, L.type === "list" && s.push(p.blockquoteStart.test(ie) ? _[A] : ie);
            }
            if (L = void 0, S === r || !p.blockquoteStart.test(t[S])) break;
            continue;
          }
          if (S = g, y = T, s.push(R), d.top = true, d.lastToken = P, this.lexer.blockTokens(R, o, true), g === r) break;
          let C = o.length - 1;
          if (O = "", !a) for (; o[C]?.type === "space"; ) O = o[C--].raw + O;
          let H = o[C]?.type;
          if (hs.has(H) || H === "list" && !a && !it(o[C].items.at(-1)?.tokens)) break;
          (H === "blockquote" || H === "list") && (L = o[C], o.length = C);
        }
      } finally {
        d.lineColumn = b, d.top = f, d.inBlockquote = h, d.lastToken = P;
      }
      return { type: "blockquote", raw: e.slice(0, y - 1), tokens: o, text: s.join(`
`) };
    }
  }
  list(e) {
    let { block: n, other: t } = this.rules, r = n.list.exec(e);
    if (r) {
      let { state: s, inlineQueue: o } = this.lexer, { pedantic: a, gfm: l } = this.options, c = l && !a, d = s.lastToken?.type;
      if (!a && (d === "text" || d === "def") && !t.listInterruptsParagraph.test(e)) return;
      let p = e, f = r[1].trim(), b = f.length > 1, h = { type: "list", raw: "", ordered: b, start: b ? +f.slice(0, -1) : "", loose: false, items: [] }, P = t.listItemRegex(b ? "\\d{1,9}\\" + f.slice(-1) : a ? "[*+-]" : "\\" + f), { lineColumn: m, top: u, ahead: k } = s, S = [], y = false, L = !this.options.pedantic && this.fences === i.prototype.fences && !this.options.extensions?.block?.length, O = [];
      for (; e && (r = P.exec(e)) && !n.hr.test(e); ) {
        let T = "", R, C = 0, H = false, I = m?.(e.length) ?? 0, E = e;
        e = e.slice(r[0].length);
        let Z = tt(r[2]), ee = r[1].length, A = a ? $e(Z, ee) : et(Z, I + ee, t), ie = t.blankLine.test(A), D = ie ? tt(e) : "", ze = ie ? 1 : A.search(t.nonSpaceChar);
        ze > 4 && (ze = 1);
        let U = a ? 2 : ee + ze;
        if (a ? T = A.replace(t.leadingSpaceTab, "") : ie || (A = A.slice(ze), s.top && !s.inBlockquote && A.includes("	") && (A = ps(A, U, this.rules)), T = A), ie && t.blankLine.test(D)) do
          e = e.slice(D.length + 1), D = tt(e);
        while (e && t.blankLine.test(D));
        else if (e) {
          let qe = t.nextBulletRegex(U), Re = t.hrRegex(U), jt = t.fencesBeginRegex(U), Nt = (a ? t.pedanticHeadingBeginRegex : t.headingBeginRegex)(U), vt = t.htmlBeginRegex(U), Un = t.blockquoteBeginRegex(U), fe = false, B = a ? -2 : -1, Oe = 0, X = 0, Wt = false, Gt = true, Fe = 0, je = "";
          for (; e; ) {
            let pt = tt(e);
            if (D = a ? pt.replace(t.listReplaceNesting, "  ") : pt, qe.test(D) || Un.test(D) || jt.test(D) || Nt.test(D) || vt.test(D) || Re.test(D)) break;
            let ge = a ? D : et(D, 0, t), Te = ge.search(t.nonSpaceChar);
            if (Te >= U || t.blankLine.test(D)) T += `
` + ge.slice(U), fe = false;
            else {
              if (ie) break;
              let te = c && t.tableDelimiterRow.test(D);
              if (!a && !fe) {
                let V = false, re = "";
                for (let v of T.slice(Fe).split(`
`)) {
                  if (je = _n(je, v, this.rules), B === -2) continue;
                  let F = v.search(t.nonSpaceChar), Le = (B === -1 || X < 0) && !Gt;
                  if (Gt = F < 0, Fe += v.length + 1, re && (F < 0 || F >= B)) {
                    re = _n(re, v.slice(B), this.rules);
                    continue;
                  }
                  if (re = "", te && F < 0 && B > 0 && !Oe) {
                    V = true;
                    continue;
                  }
                  if (V && F >= B + 4) continue;
                  if (V = false, F < 0) {
                    B = -1;
                    continue;
                  }
                  let Q = v.slice(F);
                  if (te && (X = -1), B >= 0) {
                    let se = X >= 0 ? X : B;
                    if (F >= se + 4 || nt(Q, t, te) || te && t.blockquoteListItemStart.test(Q) && !t.listInterruptsParagraph.test(Q) || F >= B && X === B && En(Q, t) || Wt && F >= se && Q[0] === ">" && En(Q.replace(t.blockquoteSetextReplace2, ""), t)) continue;
                  }
                  B = -1;
                  let K = te ? $e(v, I + U) : v, [ae, Zt] = K.includes("	") ? [K, F] : An(K, Re, this.rules), We = ae.search(t.nonSpaceChar);
                  if (We < 0) continue;
                  let _e = ae.slice(We);
                  if (We < 4 && nt(_e, t, te)) {
                    B = K.length - _e.length;
                    let se = K.indexOf(">");
                    te && se >= 0 && se < B && (B = se), Oe = ae === K ? B + 4 : 0, X = Zt, Wt = se === Zt && K.lastIndexOf(">", B) === se, (Le && Q[0] !== ">" && !t.listInterruptsParagraph.test(Q) || n.def.test(_e) || te && (K.includes("|") || K.includes(">"))) && (X = -1);
                  } else if (te && ae !== K && !t.blockquoteStart.test(K)) {
                    if (_e[0] === "<") {
                      let se = ae + T.slice(Fe - 1);
                      n.html.exec(se)?.[0] === se && (re = "?");
                    } else re = t.blockquoteFenceOpen.exec(ae)?.[1] ?? "";
                    B = K.length - ae.length, Oe = 0, V = true;
                  } else We < 4 && "`~<".includes(_e[0]) && (B = -2);
                }
                if (re || je && je !== "?") break;
                if (t.onlyMarkers.test(A) && (k ? k.depth < 2 : fs(this))) {
                  let v = xe(T), F = 2 * T.length + 100, Le = k ? 0 : Mn.get(o) ?? 2e4, Q = k ?? { left: F + Le - C, depth: 0 };
                  if (v.length <= Q.left) {
                    let K = ds(this.lexer, v, Q, R || te || c && Hn(v, t) ? (ae) => R?.has(v.length - ae) ? -1 : I + U : void 0);
                    if (k || (C = F - Math.max(Q.left - Le, 0), Q.left < Le && Mn.set(o, Math.max(Q.left, 0))), !K) {
                      H = !!te && v.includes("	");
                      break;
                    }
                  }
                }
                V && (B = -1);
              }
              let ke = A;
              if (!a && !T.includes(`
`) && !A.includes("	") && ([ke] = An(A, Re, this.rules), t.blankLine.test(ke))) break;
              let dt = !fe && ke.replace(t.tabCharGlobal, "    ").search(t.nonSpaceChar) >= 4;
              if (!fe) {
                if (dt && B < 0 || jt.test(ke) || Nt.test(ke) || vt.test(ke) || Re.test(ke)) break;
                if (!a) {
                  let V = A.replace(t.nestedContainerMarkers, "");
                  if (n.fences.test(V) || n.heading.test(V) || n.hr.test(V)) break;
                }
              }
              let Qn = !a && t.listSetextUnderline.test(D) && (dt || fe || !D.includes("	") && n.lheading.test(`${A}
${D}`)), Ne = ge.slice(Te), ve = Qn ? " ".repeat(dt ? Oe : B >= 0 && !Oe ? 0 : 4) + D.trimStart() : D;
              if (te) (R ??= /* @__PURE__ */ new Set()).add(T.length + 1), ve = D.trimStart();
              else if (B >= 0 && !Oe && X >= 0 && Te >= 4 && X + 4 <= Te + U) ve = !l && B > X && nt(Ne, t) ? Ne : " ".repeat(Math.max(X + 4, B > X ? Te : 0)) + Ne;
              else {
                let V = !a && !fe && ge.startsWith("    ") ? n.list.exec(A) : null;
                if (V?.[2]) {
                  let re = V[1].length, v = et(V[2], re, t), F = v.search(t.nonSpaceChar);
                  F > 0 && F <= 4 && !t.nestedBlockMarker.test(v.slice(F)) && Te >= re + F && t.listInterruptsParagraph.test(ge.slice(re + F)) && (ve = `    ${ge}`);
                }
                nt(Ne, t) || (X = -1);
              }
              T += `
` + ve, Fe = T.length + 1, fe = true;
            }
            ie = t.blankLine.test(D), e = e.slice(pt.length + 1), A = ge.slice(U);
          }
        }
        let Ft = E.slice(0, E.length - e.length);
        if (h.loose || (h.loose = y, y = t.doubleBlankLine.test(Ft)), R || H || c && Hn(T, t)) {
          let qe = h.items.length;
          S[qe] = (Re) => R?.has(h.items[qe].text.length - Re) ? -1 : I + U;
        }
        h.items.push({ type: "list_item", raw: Ft, task: !!l && t.listIsTask.test(T), loose: false, text: T, tokens: [] }), L && O.push(U);
      }
      let g = h.items.at(-1);
      if (g) g.raw = xe(g.raw), g.text = xe(g.text);
      else return;
      if (h.raw = xe(p.slice(0, p.length - e.length)), k && e) return h;
      let _ = [];
      for (let T = k ? h.items.length - 1 : 0; T < h.items.length; T++) {
        let R = h.items[T];
        s.top = false, _.push(o.length), s.lineColumn = S[T];
        try {
          Bn(s, R.text.length), R.tokens = this.lexer.blockTokens(R.text, []);
        } finally {
          s.lineColumn = m, s.top = u;
        }
        if (k) return h;
        if (L && R.raw.includes("	") && R.tokens.some((C) => C.type === "code") && cs(R.tokens, R.text, R.raw, O[T], t), !h.loose) {
          for (let C of R.tokens) if (C.type === "space" && t.anyLine.test(C.raw)) {
            h.loose = true;
            break;
          }
        }
      }
      for (let T = 0; T < h.items.length; T++) {
        let R = h.items[T], C = R.tokens[0];
        if (R.task && (C?.type === "text" || C?.type === "paragraph")) {
          R.text = R.text.replace(t.listReplaceTask, ""), C.raw = C.raw.replace(t.listReplaceTask, ""), C.text = C.text.replace(t.listReplaceTask, "");
          for (let I = _[T]; I < o.length; I++) if (o[I].tokens === C.tokens) {
            o[I].src = o[I].src.replace(t.listReplaceTask, "");
            break;
          }
          let H = t.listTaskCheckbox.exec(R.raw);
          if (H) {
            let I = { type: "checkbox", raw: H[0] + " ", checked: H[0][1] === "x" || H[0][1] === "X" };
            R.checked = I.checked, h.loose ? C.tokens ? (C.raw = I.raw + C.raw, C.text = I.raw + C.text, C.tokens.unshift(I)) : R.tokens.unshift({ type: "paragraph", raw: I.raw, text: I.raw, tokens: [I] }) : R.tokens.unshift(I);
          }
        } else R.task && (R.task = false);
        if (h.loose) {
          R.loose = true;
          for (let H of R.tokens) H.type === "text" && (H.type = "paragraph");
        }
      }
      return h;
    }
  }
  html(e) {
    let n = this.rules.block.html.exec(e);
    if (n) {
      let t = this.lexer.state.lastToken?.type;
      if (!this.options.pedantic && (t === "paragraph" || t === "text" || t === "def") && !this.rules.other.htmlBeginRegex(4).test(e)) return;
      let r = Ct(n[0]), s = r === n[0] ? r : r + `
`;
      return { type: "html", block: true, raw: r, pre: n[1] === "pre" || n[1] === "script" || n[1] === "style", text: s };
    }
  }
  def(e) {
    let n = this.rules.block.def.exec(e);
    if (n) {
      if (!this.rules.other.startAngleBracket.test(n[2]) && It(n[2], "()") !== -1) return;
      let t = Ie(n[1], this.options.pedantic), r = n[2] ? n[2].replace(this.rules.other.hrefBrackets, "$1").replace(this.rules.inline.anyPunctuation, "$1") : "", s = n[3] ? n[3].substring(1, n[3].length - 1).replace(this.rules.inline.anyPunctuation, "$1") : n[3];
      return { type: "def", tag: t, raw: Y(n[0], `
`), href: r, title: s };
    }
  }
  table(e) {
    let { block: n, other: t } = this.rules, r;
    if (this.options.gfm && !this.options.pedantic) {
      let p = e.includes(`
`) && t.tableHeader.exec(e);
      if (!p) return;
      if (r = st(p, this.rules), !r || rt(e, this.lexer?.state)) {
        this.lexer && (this.lexer.state.rejectedTable = p[0]);
        return;
      }
    }
    let s = n.table.exec(e);
    if (!s || (r ??= st(s, this.rules), !r)) return;
    let [o, a] = r, l = s[3] && t.tableContent.test(s[3]) ? s[3].replace(t.tableRowBlankLine, "").split(`
`) : [], c = a.map((p) => t.tableAlignRight.test(p) ? "right" : t.tableAlignCenter.test(p) ? "center" : t.tableAlignLeft.test(p) ? "left" : null), d = (p, f) => p.map((b, h) => ({ text: b, tokens: this.lexer.inline(b), header: f, align: c[h] }));
    return { type: "table", raw: Y(s[0], `
`), header: d(o, true), align: c, rows: l.map((p) => d(Ke(p, o.length), false)) };
  }
  lheading(e) {
    let { block: n, other: t } = this.rules, s = (!this.options.pedantic && this.lexer?.state.lastToken?.type === "def" ? n.lheadingAfterDef : n.lheading).exec(e);
    if (s) {
      if (this.options.gfm && !this.options.pedantic && t.tableDelimiter.test(s[1])) for (let a = 0, l; (l = s[1].indexOf(`
`, a)) >= 0; a = l + 1) {
        let c = t.tableHeader.exec(s[1].slice(a));
        if (c && !rt(e.slice(a), this.lexer?.state)) {
          if (st(c, this.rules)) {
            this.lexer && (this.lexer.state.lheadingTableStop = e.length - a);
            return;
          }
          break;
        }
      }
      let o = s[1].trim();
      return !this.options.pedantic && o.includes(`
`) && (o = o.replace(t.setextContinuationIndent, `
`)), { type: "heading", raw: Y(s[0], `
`), depth: s[2].charAt(0) === "=" ? 1 : 2, text: o, tokens: this.lexer.inline(o) };
    }
  }
  paragraph(e) {
    let { block: n, other: t } = this.rules, r = this.lexer.state.rejectedTable, o = (r && e.startsWith(r) ? on(n.paragraph) : n.paragraph).exec(e);
    if (o) {
      let a = o[1].endsWith(`
`) ? o[1].slice(0, -1) : o[1], l = a.indexOf(`
`) === -1 && a.charCodeAt(0) > 32 ? a : a.replace(t.leadingSpaceTabGlobal, "");
      return { type: "paragraph", raw: o[0], text: l, tokens: this.lexer.inline(l) };
    }
  }
  text(e) {
    let { block: n, other: t } = this.rules, r = n.text.exec(e);
    if (r) {
      let s = this.lexer?.state, o = this.options.gfm && !this.options.pedantic, a = t.textIndentedContinuation.exec(e.slice(r[0].length))?.[0] ?? "", l = r[0] + a;
      if (a && o) {
        let d = l.lastIndexOf(`
`), p = e.slice(d + 1);
        st(t.tableHeader.exec(p), this.rules) && !rt(p, s) && (l = l.slice(0, d));
      }
      let c = l;
      return o && (a || rt(e, s) || s?.lastToken?.type === "text" && (s.inBlockquote || n.code.test(l))) ? c = l.replace(t.leadingSpaceTabGlobal, "") : a && (c = r[0] + a.replace(t.codeRemoveIndent, "")), { type: "text", raw: l, text: c, tokens: this.lexer.inline(c) };
    }
  }
  escape(e) {
    if (e.charCodeAt(0) !== 92) return;
    let n = this.rules.inline.escape.exec(e);
    if (n) return { type: "escape", raw: n[0], text: n[1] };
  }
  tag(e) {
    if (e.charCodeAt(0) !== 60) return;
    if (this.rules.inline.tag === at) {
      let t = At(this, e);
      if (t && !Ee(t, t.src.length - e.length)) return;
    }
    let n = this.rules.inline.tag.exec(e);
    if (n) return !this.lexer.state.inLink && this.rules.other.startATag.test(n[0]) ? this.lexer.state.inLink = true : this.lexer.state.inLink && this.rules.other.endATag.test(n[0]) && (this.lexer.state.inLink = false), !this.lexer.state.inRawBlock && this.rules.other.startPreScriptTag.test(n[0]) ? this.lexer.state.inRawBlock = true : this.lexer.state.inRawBlock && this.rules.other.endPreScriptTag.test(n[0]) && (this.lexer.state.inRawBlock = false), { type: "html", raw: n[0], inLink: this.lexer.state.inLink, inRawBlock: this.lexer.state.inRawBlock, block: false, text: n[0] };
  }
  link(e) {
    if (this.lexer.state.linkParenPossible === false) return;
    let n = e.charCodeAt(0);
    if (n !== 91 && n !== 33) return;
    let t = this.rules.inline.link.exec(e);
    if (t) {
      let r = t[0].charAt(0) === "!" ? 2 : 1;
      if (!this.options.pedantic && $n(e, t[1], r, this.rules, this)) return;
      let s = t[2];
      if (!this.options.pedantic && this.rules.other.startAngleBracket.test(s)) {
        if (!this.rules.other.endAngleBracket.test(s)) return;
        let c = Y(s.slice(0, -1), "\\");
        if ((s.length - c.length) % 2 === 0) return;
      } else {
        let c = It(t[2], "()");
        if (c === -2) return;
        if (c > -1) {
          let p = (t[0].charAt(0) === "!" ? 5 : 4) + t[1].length + c;
          t[2] = t[2].substring(0, c), t[0] = t[0].substring(0, p).trim(), t[3] = "";
        }
      }
      let o = Y(t[0].slice(0, -1), "\\");
      if ((t[0].length - o.length) % 2 === 0) return;
      let a = t[2], l = "";
      if (this.options.pedantic) {
        let c = this.rules.other.pedanticHrefTitle.exec(a);
        c && (a = c[1], l = c[3]);
      } else l = t[3] ? t[3].slice(1, -1) : "";
      return this.options.pedantic && (a = a.trim()), this.rules.other.startAngleBracket.test(a) && (this.options.pedantic && !this.rules.other.endAngleBracket.test(s.trim()) ? a = a.slice(1) : a = a.slice(1, -1)), Ln(t, { href: a && a.replace(this.rules.inline.anyPunctuation, "$1"), title: l && l.replace(this.rules.inline.anyPunctuation, "$1") }, t[0], this.lexer, this.rules);
    }
  }
  reflink(e, n) {
    let t = e.charCodeAt(0);
    if (t !== 91 && t !== 33) return;
    let r;
    if ((r = this.rules.inline.reflink.exec(e)) || (r = this.rules.inline.nolink.exec(e))) {
      let s = r[0].charAt(0) === "!" ? 2 : 1;
      if (!this.options.pedantic && $n(e, r[1], s, this.rules, this)) return;
      let o = n[Ie(r[2] || r[1], this.options.pedantic)];
      if (!o) {
        let a = r[0].charAt(0);
        return this.lexer.state.inRawBlock ? { type: "text", raw: a, text: a, escaped: true } : { type: "text", raw: a, text: a };
      }
      return Ln(r, o, r[0], this.lexer, this.rules);
    }
  }
  emStrong(e, n, t = "") {
    let r = e[0];
    if (r !== "*" && r !== "_") return;
    let s = n.length - e.length, o = Xe(this, n, r);
    if (o <= s) return;
    let a = this.rules.inline.emStrongLDelim.exec(e);
    if (!a || !a[1] && !a[2] && !a[3] && !a[4]) return;
    let l = t === r, c = s;
    for (; !this.options.pedantic && c > 0 && n[c - 1] === r; ) c--;
    let d = [...n.slice(Math.max(0, c - 2), c)].at(-1) ?? "", p = d === "*" || d === "_" || this.rules.inline.punctuation.test(d);
    c < s && (t = d);
    let f = c < s ? p : t === "*" || t === "_" || this.rules.inline.punctuation.test(t);
    if (a[4] && this.rules.other.unicodeAlphaNumeric.test(t)) return;
    let b = a[1] || a[3] || "";
    if (!b || !t || f) {
      let h = [...a[0]].length - 1, P, m, u = h, k = 0, S = 0, y = 0, L = 0, O = r === "*" ? "_" : "*", g = s - c + h, _ = !this.options.pedantic && !!d.trim() && (!!b || r === "*" && !p), T = r === "*" ? this.rules.inline.emStrongRDelimAst : this.rules.inline.emStrongRDelimUnd, R = s + h;
      if (o < R) return;
      n = n.slice(-1 * e.length + h);
      let C = o - R;
      for (T.lastIndex = 0; (a = T.exec(n)) !== null && !(a.index > C); ) {
        if (P = a[1] || a[2] || a[3] || a[4] || a[5] || a[6], !P) continue;
        m = [...P].length;
        let H = m > u - h, I = m <= S && !!((y + m) % 3 || !(y % 3 || m % 3));
        if (I) {
          for (; L < a.index && n[L] !== O; ) L++;
          I = L >= a.index;
        }
        if (a[3] || a[4]) {
          u += m;
          continue;
        } else if ((a[5] || a[6] || _ && H) && g % 3 && !((g + m) % 3)) {
          if (l && (a[5] || a[6])) break;
          I ? (k -= m, S -= m) : (k += m, !this.options.pedantic && (a[5] || a[6]) && (S += m, y = m));
          continue;
        }
        if (I && u <= m) {
          if (m !== S || T.lastIndex > C) break;
          S = 0, k -= m, C = n.indexOf(r, T.lastIndex);
          continue;
        }
        if (u -= m, H && (S = 0), u > 0) continue;
        m = Math.min(m, m + u + k);
        let E = [...a[0]][0].length, Z = e.slice(0, h + a.index + E + m);
        if (Math.min(h, m) % 2) {
          let A = Z.slice(1, -1);
          return { type: "em", raw: Z, text: A, tokens: this.lexer.inlineTokens(A) };
        }
        let ee = Z.slice(2, -2);
        return { type: "strong", raw: Z, text: ee, tokens: this.lexer.inlineTokens(ee) };
      }
    }
  }
  codespan(e) {
    if (e.charCodeAt(0) !== 96) return;
    let n = this.rules.inline.code === Dn ? yn(this, e) : void 0, t = n ? Ye(e, 0) : 0;
    if (n?.unclosed?.has(t)) return;
    let r = this.rules.inline.code.exec(e);
    if (!r) {
      n && (n.unclosed ??= /* @__PURE__ */ new Set()).add(t);
      return;
    }
    let s = r[2].replace(this.rules.other.newLineCharGlobal, " "), o = this.rules.other.nonSpaceChar.test(s), a = this.rules.other.startingSpaceChar.test(s) && this.rules.other.endingSpaceChar.test(s);
    return o && a && (s = s.substring(1, s.length - 1)), { type: "codespan", raw: r[0], text: s };
  }
  br(e) {
    let n = e.charCodeAt(0);
    if (n !== 32 && n !== 92 && n !== 10) return;
    let t = this.rules.inline.br.exec(e);
    if (t) return { type: "br", raw: t[0] };
  }
  del(e, n, t = "") {
    if (e.charCodeAt(0) !== 126) return;
    let r = n.length - e.length, s = Ve(this, n);
    if (s <= r) return;
    let o = this.rules.inline.delLDelim.exec(e);
    if (!o) return;
    if (!(o[1] || "") || !t || t === "*" || t === "_" || r > 0 && n[r - 1] === "_" || this.rules.inline.punctuation.test(t)) {
      let l = [...o[0]].length - 1, c, d, p = l, f = this.rules.inline.delRDelim, b = r + l;
      if (s < b) return;
      n = n.slice(-1 * e.length + l);
      let h = s - b;
      for (f.lastIndex = 0; (o = f.exec(n)) !== null && !(o.index > h); ) {
        if (c = o[1] || o[2] || o[3] || o[4] || o[5] || o[6], !c || (d = [...c].length, d !== l)) continue;
        if (o[3] || o[4]) {
          p += d;
          continue;
        }
        if (p -= d, p > 0) continue;
        d = Math.min(d, d + p);
        let P = [...o[0]][0].length, m = e.slice(0, l + o.index + P + d), u = m.slice(l, -l);
        return { type: "del", raw: m, text: u, tokens: this.lexer.inlineTokens(u) };
      }
    }
  }
  autolink(e) {
    if (e.charCodeAt(0) !== 60) return;
    let n = this.rules.inline.autolink.exec(e);
    if (n) {
      let t, r;
      return n[2] === "@" ? (t = n[1], r = "mailto:" + t) : (t = n[1], r = t), { type: "link", raw: n[0], text: t, href: r, autolink: true, tokens: [{ type: "text", raw: t, text: t }] };
    }
  }
  url(e) {
    let n;
    if (n = this.rules.inline.url.exec(e)) {
      let t = n[2] === "@", r = t ? n[0] : n[0].slice(0, Tn(n[0])), s = !n[1] && r.includes("\\") ? r.replace(this.rules.inline.anyPunctuation, "$1") : r, o = s;
      return t ? o = "mailto:" + s : n[1] === "www." && (o = "http://" + s), { type: "link", raw: r, text: s, href: o, autolink: true, tokens: [{ type: "text", raw: s, text: s }] };
    }
  }
  inlineText(e) {
    return Bt(e, this.rules.inline.text, this.lexer.state.inRawBlock);
  }
};
var { prototype: J } = z;
var ot = { space: J.space, code: J.code, fences: J.fences, heading: J.heading, hr: J.hr, blockquote: J.blockquote, list: J.list, html: J.html, def: J.def, table: J.table, lheading: J.lheading, paragraph: J.paragraph, text: J.text };
var Me = {};
function fs(i2) {
  let { lexer: e } = i2, n = e.options?.extensions;
  if (e.tokenizer !== i2 || n?.block?.length || n?.startBlock?.length || e.blockTokens !== Me.blockTokens || e.inline !== Me.inline) return false;
  for (let t in ot) {
    let r = t;
    if (i2[r] !== ot[r]) return false;
  }
  return true;
}
function Bt(i2, e, n) {
  let t = e.exec(i2);
  if (t) return { type: "text", raw: t[0], text: n ? t[0] : On(t[0]), escaped: n };
}
var qn = 9;
var Fn = 10;
var Be = 32;
var jn = 33;
var gs = 35;
var He = 42;
var ks = 43;
var Nn = 45;
var ms = 48;
var xs = 57;
var lt = 60;
var bs = 62;
var Rs = 70;
var Os = 72;
var ut = 91;
var vn = 92;
var Ht = 95;
var Wn = 96;
var Ts = 102;
var ws = 104;
var Ps = 109;
var Ss = 119;
var ys = 120;
var ct = 126;
var Cs = { ...de.normal };
var Is = { ...de.gfm };
var Ls = { ...de.pedantic };
var _s = { ...G.normal };
var As = { ...G.gfm };
var Es = { ...G.breaks };
var $s = { ...G.pedantic };
var Ms = G.normal.blockSkip;
var M = { ...ot, emStrong: z.prototype.emStrong, del: z.prototype.del, escape: z.prototype.escape, tag: z.prototype.tag, link: z.prototype.link, reflink: z.prototype.reflink, codespan: z.prototype.codespan, br: z.prototype.br, autolink: z.prototype.autolink, url: z.prototype.url, inlineText: z.prototype.inlineText };
function Bs(i2) {
  if (!i2) return false;
  for (let e in i2) if (Object.hasOwn(i2, e)) return true;
  return false;
}
function Hs(i2) {
  let { backtickRunOrEscape: e } = w, n = /* @__PURE__ */ new Set(), t = "", r = 0, s;
  for (e.lastIndex = 0; s = e.exec(i2); ) {
    let o = s.index, a = s[0].length;
    if (s[1]) t += i2.slice(r, o) + "+".repeat(a), r = o + a;
    else if (!n.has(a)) {
      let l = Je(i2, o + a, a);
      l === -1 ? n.add(a) : (t += i2.slice(r, o + a) + i2.slice(o + a, l).replaceAll("`", "+"), r = l, e.lastIndex = l + a);
    }
  }
  return t + i2.slice(r);
}
var Dt = /* @__PURE__ */ new WeakSet();
function Gn(i2, e, n) {
  let t = n || W, r = t.tokenizer;
  if (e && i2.includes("\r") && (i2 = i2.replace(w.carriageReturn, `
`)), !r && !t.extensions && !t.hooks?.emStrongMask) {
    let c = new q(n);
    return e ? c.inlineTokens(i2) : c.lex(i2);
  }
  let s = r?.lexer, o = r?.options, a = r?.rules, l = new q(n);
  Dt.add(l);
  try {
    return e ? l.inlineTokens(i2) : l.lex(i2);
  } finally {
    Dt.delete(l), r && s && o && a && Dt.has(s) && (r.lexer = s, r.options = o, r.rules = a);
  }
}
var q = class {
  tokens;
  options;
  state;
  inlineQueue;
  tokenizer;
  #e;
  #t = false;
  constructor(e) {
    this.tokens = [], this.tokens.links = /* @__PURE__ */ Object.create(null), this.options = e || W, this.options.tokenizer = this.options.tokenizer || new z(), this.tokenizer = this.options.tokenizer, this.tokenizer.options = this.options, this.tokenizer.lexer = this, this.inlineQueue = [], this.state = { inLink: false, inRawBlock: false, linkEmitted: false, linkParenPossible: true, top: true, inBlockquote: false };
    let n = { other: w, block: de.normal, inline: G.normal };
    this.options.pedantic ? (n.block = de.pedantic, n.inline = G.pedantic) : this.options.gfm && (n.block = de.gfm, this.options.breaks ? n.inline = G.breaks : n.inline = G.gfm), this.tokenizer.rules = n;
  }
  #n(e, n) {
    let t = e === this.#e ? this.#t : e.raw.endsWith(`
`);
    e.raw += (t ? "" : `
`) + n, this.#e = e, this.#t = n.length > 0 ? n.endsWith(`
`) : true;
  }
  static get rules() {
    return { block: de, inline: G };
  }
  static lex(e, n) {
    return Gn(e, false, n);
  }
  static lexInline(e, n) {
    return Gn(e, true, n);
  }
  lex(e) {
    e.includes("\r") && (e = e.replace(w.carriageReturn, `
`)), this.blockTokens(e, this.tokens);
    for (let n = 0; n < this.inlineQueue.length; n++) {
      let t = this.inlineQueue[n];
      this.state.inRawBlock = false, this.state.inLink = false, this.inlineTokens(t.src, t.tokens);
    }
    return this.inlineQueue = [], this.tokens;
  }
  blockTokens(e, n = [], t = false) {
    let r = this.tokenizer;
    r.lexer = this;
    let s = this.state.lastToken, o = this.state.top, a = this.options.pedantic;
    a && (e = e.replace(w.tabCharGlobal, "    ").replace(w.spaceLine, ""));
    let l = false, c = 0, d = 1 / 0, p, f = this.options.gfm && !a, b = f && r.paragraph === M.paragraph, h = r.rules.block, P = a ? Ls : this.options.gfm ? Is : Cs, m = h.newline === P.newline && h.code === P.code && h.fences === P.fences && h.heading === P.heading && h.hr === P.hr && h.blockquote === P.blockquote && h.list === P.list && h.html === P.html && h.def === P.def && h.table === P.table && h.lheading === P.lheading && h.lheadingAfterDef === P.lheadingAfterDef && h.text === P.text && r.space === M.space && r.code === M.code && r.fences === M.fences && r.heading === M.heading && r.hr === M.hr && r.blockquote === M.blockquote && r.list === M.list && r.html === M.html && r.def === M.def && r.table === M.table && r.lheading === M.lheading;
    for (; e; ) {
      if (e.length < d) d = e.length;
      else {
        this.#r(e.charCodeAt(0));
        break;
      }
      this.state.lastToken = n.at(-1);
      let u;
      if (this.options.extensions?.block?.some((g) => (u = g.call({ lexer: this }, e, n)) ? (e = e.substring(u.raw.length), n.push(u), l = false, true) : false)) continue;
      let k = 0, S = 0, y = 0;
      if (m) if (S = e.charCodeAt(0), S === Be) {
        for (k = 1; k < 4 && e.charCodeAt(k) === Be; ) k++;
        y = k < 4 ? e.charCodeAt(k) : Be;
      } else y = S;
      if ((!m || S === Fn || S === Be || S === qn) && (u = r.space(e))) {
        e = e.substring(u.raw.length);
        let g = n.at(-1);
        u.raw.length === 1 && g !== void 0 ? (g.raw += u.raw, g === this.#e && (this.#t = u.raw === `
`)) : (n.push(u), l = false);
        continue;
      }
      if ((!m || k === 4 || y === qn) && (u = r.code(e))) {
        e = e.substring(u.raw.length);
        let g = n.at(-1);
        g?.type === "paragraph" || g?.type === "text" ? (this.#n(g, u.raw), g.text += `
` + Y(u.text, `
`).replace(w.leadingSpaceTabGlobal, ""), this.inlineQueue.at(-1).src = g.text, l && u.raw.includes(`
`) && w.lheadingContInterrupt.test(u.raw) && (l = false)) : (n.push(u), l = false);
        continue;
      }
      if ((!m || !a && k < 4 && (y === Wn || y === ct)) && (u = r.fences(e))) {
        e = e.substring(u.raw.length), n.push(u), l = false;
        continue;
      }
      if ((!m || k < 4 && y === gs) && (u = r.heading(e))) {
        e = e.substring(u.raw.length), n.push(u), l = false;
        continue;
      }
      if ((!m || k < 4 && (y === Nn || y === Ht || y === He)) && (u = r.hr(e))) {
        e = e.substring(u.raw.length), n.push(u), l = false;
        continue;
      }
      if ((!m || k < 4 && y === bs) && (u = r.blockquote(e))) {
        e = e.substring(u.raw.length), n.push(u), l = false;
        continue;
      }
      if ((!m || k < 4 && (y === He || y === ks || y === Nn || y >= ms && y <= xs)) && (u = r.list(e))) {
        e = e.substring(u.raw.length), n.push(u), l = false;
        continue;
      }
      if ((!m || (a ? k === 4 || y === lt : k < 4 && y === lt)) && (u = r.html(e))) {
        e = e.substring(u.raw.length), n.push(u), l = false;
        continue;
      }
      if ((!m || (a ? k === 4 || y === ut : k < 4 && y === ut)) && (u = r.def(e))) {
        e = e.substring(u.raw.length);
        let g = n.at(-1);
        g?.type === "paragraph" || g?.type === "text" ? (this.#n(g, u.raw), g.text += `
` + u.raw.replace(w.leadingSpaceTabGlobal, ""), this.inlineQueue.at(-1).src = g.text, l && u.raw.includes(`
`) && w.lheadingContInterrupt.test(u.raw) && (l = false)) : (this.tokens.links[u.tag] || (this.tokens.links[u.tag] = { href: u.href, title: u.title }), n.push(u), l = false);
        continue;
      }
      let L;
      if ((!m || f && (L = e.indexOf(`
`) !== -1)) && (u = r.table(e))) {
        e = e.substring(u.raw.length), n.push(u), l = false;
        continue;
      }
      if (l && e.length < c && (l = false, c = 0), !l && (!m || (L ?? e.indexOf(`
`) !== -1))) {
        if (u = r.lheading(e)) {
          e = e.substring(u.raw.length), n.push(u), c = 0;
          continue;
        }
        this.state.lheadingTableStop ? (c = this.state.lheadingTableStop, this.state.lheadingTableStop = void 0) : c = 0;
      }
      let O = e;
      if (this.options.extensions?.startBlock) {
        let g = 1 / 0, _ = e.slice(1), T;
        this.options.extensions.startBlock.forEach((R) => {
          T = R.call({ lexer: this }, _), typeof T == "number" && T >= 0 && (g = Math.min(g, T));
        }), g < 1 / 0 && g >= 0 && (O = e.substring(0, g + 1));
      }
      if (this.state.top && (u = r.paragraph(O))) {
        let g = n.at(-1);
        (t || g === p && b) && g?.type === "paragraph" ? (this.#n(g, u.raw), g.text += `
` + u.text, this.inlineQueue.pop(), this.inlineQueue.at(-1).src = g.text, p = g) : (n.push(u), p = u), t = O.length !== e.length, e = e.substring(u.raw.length), l = false;
        continue;
      }
      if (u = r.text(e)) {
        e = e.substring(u.raw.length), e.indexOf(`
`, 1) !== -1 && !a && m && r.text === M.text && (l ? w.lheadingLineInterrupt.test(u.raw) && (l = false) : !w.lheadingStartBlocker.test(u.raw) && !w.lheadingLineInterrupt.test(u.raw) && (l = true));
        let g = n.at(-1);
        g?.type === "text" ? (this.#n(g, u.raw), g.text += `
` + u.text, this.inlineQueue.pop(), this.inlineQueue.at(-1).src = g.text) : n.push(u);
        continue;
      }
      if (e) {
        this.#r(e.charCodeAt(0));
        break;
      }
    }
    return this.state.top = o, this.state.rejectedTable = void 0, this.state.lastToken = s, n;
  }
  inline(e, n = []) {
    return this.inlineQueue.push({ src: e, tokens: n }), n;
  }
  #i(e) {
    if (!e.includes("[")) return false;
    let n = this.tokenizer.rules.inline.link;
    for (let t of e.matchAll(this.tokenizer.rules.inline.blockSkip)) if (n.test(t[0]) && e.charAt(t.index - 1) !== "!") return true;
    for (let t of e.matchAll(this.tokenizer.rules.inline.reflinkSearch)) {
      let r = t[0], s = r.lastIndexOf("[");
      if (!(r.charAt(0) === "!" || !Object.hasOwn(this.tokens.links, Ie(r.slice(s + 1, -1), this.options.pedantic))) && !(s > 1 && this.#i(r.slice(1, s - 1)))) return true;
    }
    return false;
  }
  inlineTokens(e, n = []) {
    this.tokenizer.lexer = this;
    let t = this.state.linkParenPossible;
    this.state.linkParenPossible = e.includes(")");
    try {
      return this.#a(e, n);
    } finally {
      this.state.linkParenPossible = t;
    }
  }
  #a(e, n) {
    let t = e.includes("*") || e.includes("_") || e.includes("~"), r = e.indexOf("<"), s = r !== -1 && e.indexOf("<", r + 1) !== -1 ? { src: e, currentSrc: e } : void 0, o = e.includes("\\`") ? { currentSrc: e } : void 0, a = this.tokenizer, l = a.emStrong === M.emStrong && a.del === M.del, c = l && a.escape === M.escape && a.tag === M.tag && a.link === M.link && a.reflink === M.reflink && a.codespan === M.codespan && a.br === M.br && a.autolink === M.autolink, d = a.rules.inline, p = this.options.pedantic ? $s : this.options.gfm ? this.options.breaks ? Es : As : _s, f = c && d.escape === p.escape && d.tag === p.tag && d.link === p.link && d.reflink === p.reflink && d.nolink === p.nolink && d.emStrongLDelim === p.emStrongLDelim && d.code === p.code && d.br === p.br && d.delLDelim === p.delLDelim && d.autolink === p.autolink, b = t || this.options.hooks?.emStrongMask || !l || d.emStrongLDelim !== p.emStrongLDelim || d.delLDelim !== p.delLDelim ? this.#u(e, o !== void 0, s) : e;
    if (!t && !s && !o) return this.#o(e, b, n, false, f);
    let h = t && f && !this.options.extensions?.inline?.length && a.url === M.url && a.inlineText === M.inlineText;
    wn(a, t ? b : void 0, s, o);
    try {
      return this.#o(e, b, n, h, f, s, o);
    } finally {
      Pn(a);
    }
  }
  #s(e, n) {
    let t = e.at(-1);
    t?.type === "text" && !!t.escaped === this.state.inRawBlock ? (t.raw += n, t.text += n) : e.push({ type: "text", raw: n, text: n, escaped: this.state.inRawBlock });
  }
  #o(e, n, t, r, s, o, a) {
    let l = this.tokenizer, c = l.url === M.url && l.inlineText === M.inlineText && mn(l.rules.inline), d = e.length, p = c && e.includes("@") ? e.matchAll(c.bare) : void 0, f = p?.next().value, b = false, h = "", P = 1 / 0, m = -1;
    for (; e; ) {
      if (o && (o.currentSrc = e), a && (a.currentSrc = e), e.length < P) P = e.length;
      else {
        this.#r(e.charCodeAt(0));
        break;
      }
      b || (h = ""), b = false;
      let u;
      if (this.options.extensions?.inline?.some((O) => (u = O.call({ lexer: this }, e, t)) ? (e = e.substring(u.raw.length), t.push(u), true) : false)) continue;
      let k = e.charCodeAt(0);
      if ((!s || k === vn) && (u = l.escape(e))) {
        e = e.substring(u.raw.length), t.push(u);
        continue;
      }
      if ((!s || k === lt) && (u = l.tag(e))) {
        e = e.substring(u.raw.length), t.push(u);
        continue;
      }
      if ((!s || k === ut || k === jn) && (u = l.link(e))) {
        e = e.substring(u.raw.length), t.push(u);
        continue;
      }
      if ((!s || k === ut || k === jn) && (u = l.reflink(e, this.tokens.links))) {
        e = e.substring(u.raw.length);
        let O = t.at(-1);
        u.type === "text" && O?.type === "text" && !!O.escaped == !!u.escaped ? (O.raw += u.raw, O.text += u.text) : t.push(u);
        continue;
      }
      if (r && (k === He || k === Ht)) {
        let O = k === He ? "*" : "_", g = n.length - e.length, _ = Xe(l, n, O);
        if (_ <= g || g >= m) {
          let T = false;
          if (O === "_" && p && !this.state.inLink) {
            for (; f && f.index + f[0].length <= g; ) f = p.next().value;
            T = !!f && f.index + f[1].length <= g;
          }
          if (!T) {
            let R = 1;
            for (; R < e.length && e.charCodeAt(R) === k; ) R++;
            if (_ <= g) {
              this.#s(t, e.substring(0, R)), e = e.substring(R), h = O, b = true;
              continue;
            }
            if (m = g + R, R > 2) {
              let C = Sn(l, n, O, g + R), H = R - C;
              if (H > 0) {
                this.#s(t, e.slice(0, H)), e = e.slice(H), O !== "_" && (h = O), b = true;
                continue;
              }
            }
          }
        }
      } else if (r && k === ct) {
        let O = n.length - e.length;
        if (Ve(l, n) <= O) {
          let _ = 1;
          for (; _ < e.length && e.charCodeAt(_) === ct; ) _++;
          this.#s(t, e.substring(0, _)), e = e.substring(_), h = "~", b = true;
          continue;
        }
      }
      if ((!s || k === He || k === Ht) && (u = l.emStrong(e, n, h))) {
        e = e.substring(u.raw.length), t.push(u);
        continue;
      }
      if ((!s || k === Wn) && (u = l.codespan(e))) {
        e = e.substring(u.raw.length), t.push(u);
        continue;
      }
      if ((!s || k === Be || k === vn || k === Fn) && (u = l.br(e))) {
        e = e.substring(u.raw.length), t.push(u);
        continue;
      }
      if ((!s || k === ct) && (u = l.del(e, n, h))) {
        e = e.substring(u.raw.length), t.push(u);
        continue;
      }
      if ((!s || k === lt) && (u = l.autolink(e))) {
        e = e.substring(u.raw.length), t.push(u);
        continue;
      }
      let S = 1 / 0, y = 1 / 0;
      if (p && !this.state.inLink) {
        let O = d - e.length;
        for (; f && f.index + f[0].length <= O; ) f = p.next().value;
        f && (S = f.index + f[1].length - O, y = f.index + f[0].length - O);
      }
      if (!this.state.inLink && (!c || S <= 0 || (k === ws || k === Os || k === Ts || k === Rs || k === Ss || k === Ps || k === ys) && c.urlStart.test(e)) && (u = l.url(e))) {
        e = e.substring(u.raw.length), t.push(u);
        continue;
      }
      let L = e;
      if (this.options.extensions?.startInline) {
        let O = 1 / 0, g = e.slice(1), _;
        this.options.extensions.startInline.forEach((T) => {
          _ = T.call({ lexer: this }, g), typeof _ == "number" && _ >= 0 && (O = Math.min(O, _));
        }), O < 1 / 0 && O >= 0 && (L = e.substring(0, O + 1));
      }
      if (S > 0 && y < L.length && (L = L.slice(0, S)), u = c ? Bt(L, c.text, this.state.inRawBlock) : l.inlineText(L), u) {
        if (e = e.substring(u.raw.length), u.raw.slice(-1) !== "_") {
          let g = u.raw, _ = g.charCodeAt(g.length - 1);
          h = _ >= 56320 && _ <= 57343 && g.length >= 2 && g.charCodeAt(g.length - 2) >= 55296 && g.charCodeAt(g.length - 2) <= 56319 ? g.slice(-2) : g.slice(-1);
        }
        b = true;
        let O = t.at(-1);
        O?.type === "text" && !!O.escaped == !!u.escaped ? (O.raw += u.raw, O.text += u.text) : t.push(u);
        continue;
      }
      if (e) {
        this.#r(e.charCodeAt(0));
        break;
      }
    }
    return t;
  }
  #l(e, n, t) {
    let { blockSkip: r, tag: s, autolink: o } = this.tokenizer.rules.inline, a = s === at, l = o === $t, c = t && e !== n, d = "", p = 0, f;
    for (r.lastIndex = 0; f = r.exec(e); ) {
      let b = f.index + (f[2] ? f[2].length : 0), h = f.index + f[0].length, P = f.groups?.b;
      if (P && n[h - P.length - 1] === "`") {
        r.lastIndex = b + P.length;
        continue;
      }
      if (e.charAt(b) === "<") {
        let m = !a || !t || Ee(t, b), u = !l || !t || f[0] !== "<" || c && (t.lastGt ??= n.lastIndexOf(">")) > b;
        if (!m && !u) {
          r.lastIndex = b + 1;
          continue;
        }
        let k = n.slice(b), S = m && s.exec(k) || u && o.exec(k);
        if (!S) {
          r.lastIndex = b + 1;
          continue;
        }
        h = b + S[0].length, r.lastIndex = h;
      }
      d += e.slice(p, b) + "[" + "a".repeat(h - b - 2) + "]", p = h;
    }
    return d + e.slice(p);
  }
  #u(e, n, t) {
    let r = e;
    if (Bs(this.tokens.links) && e.includes("[")) {
      let a = this.tokenizer.rules.inline.reflinkSearch, l = (c) => {
        let d = "", p = 0, f, b = a.lastIndex;
        for (a.lastIndex = 0; f = a.exec(c); ) {
          let h = f[0], P = f.index + (h.charAt(0) === "!" ? 1 : 0), m = 0;
          for (; c[P - m - 1] === "\\"; ) m++;
          if (m % 2 === 1) {
            a.lastIndex = P + 1;
            continue;
          }
          let u = h.lastIndexOf("[");
          if (!Object.hasOwn(this.tokens.links, Ie(h.slice(u + 1, -1), this.options.pedantic))) continue;
          let k = "[" + "a".repeat(h.length - 2) + "]";
          if (u > 1 && h.charAt(0) !== "!") {
            let S = h.slice(1, u - 1), y = a.lastIndex;
            a.lastIndex = 0;
            let L = this.#i(S);
            a.lastIndex = y, L && (k = "[" + l(S) + "][" + "a".repeat(h.length - u - 2) + "]", a.lastIndex = y);
          }
          d += c.slice(p, f.index) + k, p = f.index + h.length;
        }
        return a.lastIndex = b, d + c.slice(p);
      };
      r = l(r);
    }
    let s = this.tokenizer.rules.inline, { anyPunctuationOutsideCode: o } = s;
    return n && o === Mt ? r = Hs(r) : (o !== Mt || r.includes("\\") || r.includes("`")) && (r = r.replace(o, (a, l, c) => c ? "+".repeat(a.length) : l ? l + a.slice(l.length, -l.length).replaceAll("`", "+") + l : a)), (s.blockSkip !== Ms || r.includes("[") || r.includes("`") || r.includes("<")) && (r = this.#l(r, e, t)), r = this.options.hooks?.emStrongMask?.call({ lexer: this }, r) ?? r, r;
  }
  #r(e) {
    let n = "Infinite loop on byte: " + e;
    if (this.options.silent) console.error(n);
    else throw new Error(n);
  }
};
Me.blockTokens = q.prototype.blockTokens;
Me.inline = q.prototype.inline;
function zt(i2, e = false) {
  let n;
  for (let t = 0; t < i2.length; t++) {
    let r = i2[t], s = r;
    if (r.type === "codespan" || r.type === "escape" || e && r.type === "text") {
      let o = N(r.text, true);
      o !== r.text && (s = { ...r, text: o });
    } else if (r.type === "link" && r.autolink) {
      let o = N(r.text, true), a = r.tokens, l = a && (a.length === 1 && a[0].type === "text" && a[0].text === r.text ? o !== r.text ? [{ ...a[0], text: o }] : a : zt(a, true));
      (o !== r.text || l !== a) && (s = l !== a ? { ...r, text: o, tokens: l } : { ...r, text: o });
    } else if ("tokens" in r && r.tokens) {
      let o = zt(r.tokens, e);
      o !== r.tokens && (s = { ...r, tokens: o });
    }
    s !== r ? (n || (n = i2.slice(0, t)), n.push(s)) : n && n.push(r);
  }
  return n || i2;
}
var oe = class {
  options;
  parser;
  constructor(e) {
    this.options = e || W;
  }
  space(e) {
    return "";
  }
  code({ text: e, lang: n, escaped: t }) {
    let r = (n || "").trim().match(w.notSpaceStart)?.[0], s = e ? e.replace(w.endingNewline, "") + `
` : "";
    return r ? '<pre><code class="language-' + N(r) + '">' + (t ? s : N(s, true)) + `</code></pre>
` : "<pre><code>" + (t ? s : N(s, true)) + `</code></pre>
`;
  }
  blockquote({ tokens: e }) {
    return `<blockquote>
${this.parser.parse(e)}</blockquote>
`;
  }
  html({ text: e }) {
    return e;
  }
  def(e) {
    return "";
  }
  heading({ tokens: e, depth: n }) {
    return `<h${n}>${this.parser.parseInline(e)}</h${n}>
`;
  }
  hr(e) {
    return `<hr>
`;
  }
  list(e) {
    let n = e.ordered, t = e.start, r = "";
    for (let a = 0; a < e.items.length; a++) {
      let l = e.items[a];
      r += this.listitem(l);
    }
    let s = n ? "ol" : "ul", o = n && t !== 1 ? ' start="' + t + '"' : "";
    return "<" + s + o + `>
` + r + "</" + s + `>
`;
  }
  listitem(e) {
    return `<li>${this.parser.parse(e.tokens)}</li>
`;
  }
  checkbox({ checked: e }) {
    return "<input " + (e ? 'checked="" ' : "") + 'disabled="" type="checkbox"> ';
  }
  paragraph({ tokens: e }) {
    return `<p>${this.parser.parseInline(e)}</p>
`;
  }
  table(e) {
    let n = "", t = "";
    for (let s = 0; s < e.header.length; s++) t += this.tablecell(e.header[s]);
    n += this.tablerow({ text: t });
    let r = "";
    for (let s = 0; s < e.rows.length; s++) {
      let o = e.rows[s];
      t = "";
      for (let a = 0; a < o.length; a++) t += this.tablecell(o[a]);
      r += this.tablerow({ text: t });
    }
    return r && (r = `<tbody>${r}</tbody>`), `<table>
<thead>
` + n + `</thead>
` + r + `</table>
`;
  }
  tablerow({ text: e }) {
    return `<tr>
${e}</tr>
`;
  }
  tablecell(e) {
    let n = this.parser.parseInline(e.tokens), t = e.header ? "th" : "td";
    return (e.align ? `<${t} align="${e.align}">` : `<${t}>`) + n + `</${t}>
`;
  }
  strong({ tokens: e }) {
    return `<strong>${this.parser.parseInline(e)}</strong>`;
  }
  em({ tokens: e }) {
    return `<em>${this.parser.parseInline(e)}</em>`;
  }
  codespan({ text: e }) {
    return `<code>${N(e, true)}</code>`;
  }
  br(e) {
    return "<br>";
  }
  del({ tokens: e }) {
    return `<del>${this.parser.parseInline(e)}</del>`;
  }
  link({ href: e, title: n, text: t, tokens: r, autolink: s }) {
    let o = s ? N(t, true) : this.parser.parseInline(r), a = yt(e);
    if (a === null) return o;
    e = N(a, s);
    let l = '<a href="' + e + '"';
    return n && (l += ' title="' + N(n) + '"'), l += ">" + o + "</a>", l;
  }
  image({ href: e, title: n, text: t, tokens: r }) {
    r && (t = this.parser.parseInline(zt(r), this.parser.textRenderer));
    let s = yt(e);
    if (s === null) return N(t);
    e = s;
    let o = `<img src="${N(e)}" alt="${N(t)}"`;
    return n && (o += ` title="${N(n)}"`), o += ">", o;
  }
  text(e) {
    return "tokens" in e && e.tokens ? this.parser.parseInline(e.tokens) : "escaped" in e && e.escaped ? e.text : N(e.text);
  }
};
var ce = class {
  parser;
  strong({ text: e, tokens: n }) {
    return n ? this.parser.parseInline(n, this) : e;
  }
  em({ text: e, tokens: n }) {
    return n ? this.parser.parseInline(n, this) : e;
  }
  codespan({ text: e }) {
    return e;
  }
  del({ text: e, tokens: n }) {
    return n ? this.parser.parseInline(n, this) : e;
  }
  html({ text: e }) {
    return e;
  }
  text({ text: e }) {
    return e;
  }
  link({ text: e, tokens: n }) {
    return n ? this.parser.parseInline(n, this) : e;
  }
  image({ text: e, tokens: n }) {
    return n ? this.parser.parseInline(n, this) : e;
  }
  br() {
    return `
`;
  }
  checkbox({ raw: e }) {
    return e;
  }
};
var qt = /* @__PURE__ */ new WeakSet();
function Zn(i2, e, n) {
  let t = (n || W).renderer, r = t?.parser, s = t?.options, o = new j(n);
  if (!t) return e ? o.parseInline(i2) : o.parse(i2);
  qt.add(o);
  try {
    return e ? o.parseInline(i2) : o.parse(i2);
  } finally {
    qt.delete(o), r && s && qt.has(r) && (t.parser = r, t.options = s);
  }
}
var j = class {
  options;
  renderer;
  textRenderer;
  constructor(e) {
    this.options = e || W, this.options.renderer = this.options.renderer || new oe(), this.renderer = this.options.renderer, this.renderer.options = this.options, this.renderer.parser = this, this.textRenderer = new ce(), this.textRenderer.parser = this;
  }
  static parse(e, n) {
    return Zn(e, false, n);
  }
  static parseInline(e, n) {
    return Zn(e, true, n);
  }
  parse(e) {
    this.renderer.parser = this;
    let n = this.options.extensions?.renderers, t = "";
    for (let r = 0; r < e.length; r++) {
      let s = e[r];
      if (n && Object.hasOwn(n, s.type) && n[s.type]) {
        let a = s, l = n[a.type].call({ parser: this }, a);
        if (l !== false || !["space", "hr", "heading", "code", "table", "blockquote", "list", "checkbox", "html", "def", "paragraph", "text"].includes(a.type)) {
          t += l === false ? "" : l ?? "";
          continue;
        }
      }
      let o = s;
      switch (o.type) {
        case "space": {
          t += this.renderer.space(o);
          break;
        }
        case "hr": {
          t += this.renderer.hr(o);
          break;
        }
        case "heading": {
          t += this.renderer.heading(o);
          break;
        }
        case "code": {
          t += this.renderer.code(o);
          break;
        }
        case "table": {
          t += this.renderer.table(o);
          break;
        }
        case "blockquote": {
          t += this.renderer.blockquote(o);
          break;
        }
        case "list": {
          t += this.renderer.list(o);
          break;
        }
        case "checkbox": {
          t += this.renderer.checkbox(o);
          break;
        }
        case "html": {
          t += this.renderer.html(o);
          break;
        }
        case "def": {
          t += this.renderer.def(o);
          break;
        }
        case "paragraph": {
          t += this.renderer.paragraph(o);
          break;
        }
        case "text": {
          t += this.renderer.text(o);
          break;
        }
        default: {
          let a = 'Token with "' + o.type + '" type was not found.';
          if (this.options.silent) return console.error(a), "";
          throw new Error(a);
        }
      }
    }
    return t;
  }
  parseInline(e, n = this.renderer) {
    n.parser = this;
    let t = this.options.extensions?.renderers, r = "";
    for (let s = 0; s < e.length; s++) {
      let o = e[s];
      if (t && Object.hasOwn(t, o.type) && t[o.type]) {
        let l = t[o.type].call({ parser: this }, o);
        if (l !== false || !["escape", "html", "link", "image", "checkbox", "strong", "em", "codespan", "br", "del", "text"].includes(o.type)) {
          r += l === false ? "" : l ?? "";
          continue;
        }
      }
      let a = o;
      switch (a.type) {
        case "escape": {
          r += n.text(a);
          break;
        }
        case "html": {
          r += n.html(a);
          break;
        }
        case "link": {
          r += n.link(a);
          break;
        }
        case "image": {
          r += n.image(a);
          break;
        }
        case "checkbox": {
          r += n.checkbox(a);
          break;
        }
        case "strong": {
          r += n.strong(a);
          break;
        }
        case "em": {
          r += n.em(a);
          break;
        }
        case "codespan": {
          r += n.codespan(a);
          break;
        }
        case "br": {
          r += n.br(a);
          break;
        }
        case "del": {
          r += n.del(a);
          break;
        }
        case "text": {
          r += n.text(a);
          break;
        }
        default: {
          let l = 'Token with "' + a.type + '" type was not found.';
          if (this.options.silent) return console.error(l), "";
          throw new Error(l);
        }
      }
    }
    return r;
  }
};
var ne = class {
  options;
  block;
  constructor(e) {
    this.options = e || W;
  }
  static passThroughHooks = /* @__PURE__ */ new Set(["preprocess", "postprocess", "processAllTokens", "emStrongMask"]);
  static passThroughHooksRespectAsync = /* @__PURE__ */ new Set(["preprocess", "postprocess", "processAllTokens"]);
  preprocess(e) {
    return e;
  }
  postprocess(e) {
    return e;
  }
  processAllTokens(e) {
    return e;
  }
  emStrongMask(e) {
    return e;
  }
  provideLexer(e = this.block) {
    return e ? q.lex : q.lexInline;
  }
  provideParser(e = this.block) {
    return e ? j.parse : j.parseInline;
  }
};
var Ds = /* @__PURE__ */ new Set(["options", "parser"]);
var zs = /* @__PURE__ */ new Set(["options", "rules", "lexer"]);
var qs = /* @__PURE__ */ new Set(["options", "block"]);
function he(i2, e) {
  if (Array.isArray(e)) for (let n = 0; n < e.length; n++) i2.push(e[n]);
  else i2.push(e);
}
var De = class {
  #e = 0;
  defaults = we();
  options = this.setOptions;
  parse = this.#t(true);
  parseInline = this.#t(false);
  Parser = j;
  Renderer = oe;
  TextRenderer = ce;
  Lexer = q;
  Tokenizer = z;
  Hooks = ne;
  constructor(...e) {
    this.use(...e);
  }
  walkTokens(e, n) {
    return this.walkTokensWithExtensions(e, n, this.defaults.extensions);
  }
  walkTokensWithExtensions(e, n, t) {
    let r = [];
    for (let s of e) switch (he(r, n.call(this, s)), s.type) {
      case "table": {
        let o = s;
        for (let a of o.header) he(r, this.walkTokensWithExtensions(a.tokens, n, t));
        for (let a of o.rows) for (let l of a) he(r, this.walkTokensWithExtensions(l.tokens, n, t));
        break;
      }
      case "list": {
        let o = s;
        he(r, this.walkTokensWithExtensions(o.items, n, t));
        break;
      }
      default: {
        let o = s, a = t?.childTokens && Object.hasOwn(t.childTokens, o.type) ? t.childTokens[o.type] : void 0;
        a ? a.forEach((l) => {
          if (o[l]) {
            let c = o[l].flat(1 / 0);
            he(r, this.walkTokensWithExtensions(c, n, t));
          }
        }) : o.tokens && he(r, this.walkTokensWithExtensions(o.tokens, n, t));
      }
    }
    return r;
  }
  use(...e) {
    return e.forEach((n) => {
      let t = { ...n };
      if (t.async = this.defaults.async || t.async || false, n.extensions) {
        let r = this.defaults.extensions || { renderers: /* @__PURE__ */ Object.create(null), childTokens: /* @__PURE__ */ Object.create(null) };
        n.extensions.forEach((s) => {
          if (!s.name) throw new Error("extension name required");
          if ("renderer" in s && s.renderer) {
            let o = s.renderer, a = r.renderers[s.name];
            a ? r.renderers[s.name] = function(...l) {
              let c = o.apply(this, l);
              return c === false && (c = a.apply(this, l)), c;
            } : r.renderers[s.name] = o;
          }
          if ("tokenizer" in s && s.tokenizer) {
            if (!s.level || s.level !== "block" && s.level !== "inline") throw new Error("extension level must be 'block' or 'inline'");
            let o = r[s.level];
            o ? o.unshift(s.tokenizer) : r[s.level] = [s.tokenizer], s.start && (s.level === "block" ? r.startBlock ? r.startBlock.push(s.start) : r.startBlock = [s.start] : s.level === "inline" && (r.startInline ? r.startInline.push(s.start) : r.startInline = [s.start]));
          }
          "childTokens" in s && s.childTokens && (r.childTokens[s.name] = s.childTokens);
        }), t.extensions = r;
      } else "extensions" in t && delete t.extensions;
      if (n.renderer) {
        let r = this.defaults.renderer || new oe(this.defaults);
        for (let s in n.renderer) {
          if (!(s in r) || s in Object.prototype) throw new Error(`renderer '${s}' does not exist`);
          if (Ds.has(s)) continue;
          let o = s, a = n.renderer[o];
          if (a === void 0) continue;
          let l = r[o];
          r[o] = (...c) => {
            let d = a.apply(r, c);
            return d === false && (d = l.apply(r, c)), d === false ? "" : d ?? "";
          };
        }
        t.renderer = r;
      } else "renderer" in t && delete t.renderer;
      if (n.tokenizer) {
        let r = this.defaults.tokenizer || new z(this.defaults);
        for (let s in n.tokenizer) {
          if (!(s in r) || s in Object.prototype) throw new Error(`tokenizer '${s}' does not exist`);
          if (zs.has(s)) continue;
          let o = s, a = n.tokenizer[o];
          if (a === void 0) continue;
          let l = r[o];
          r[o] = (...c) => {
            let d = a.apply(r, c);
            return d === false && (d = l.apply(r, c)), d;
          };
        }
        t.tokenizer = r;
      } else "tokenizer" in t && delete t.tokenizer;
      if (n.hooks) {
        let r = this.defaults.hooks || new ne();
        for (let s in n.hooks) {
          if (!(s in r) || s in Object.prototype) throw new Error(`hook '${s}' does not exist`);
          if (qs.has(s)) continue;
          let o = s, a = n.hooks[o];
          if (a === void 0) continue;
          let l = r[o];
          if (ne.passThroughHooks.has(s)) {
            let c = ne.passThroughHooksRespectAsync.has(s);
            r[o] = function(d) {
              let p = (this && typeof this == "object" ? "options" in this && this.options ? this : "lexer" in this ? this.lexer?.options?.hooks : void 0 : void 0) ?? r;
              if (c && p.options.async) return (async () => {
                let b = await a.call(p, d);
                return l.call(p, b);
              })();
              let f = a.call(p, d);
              return l.call(p, f);
            };
          } else r[o] = function(...c) {
            let d = this && typeof this == "object" && this.options ? this : r;
            if (d.options.async) return (async () => {
              let f = await a.apply(d, c);
              return f === false && (f = await l.apply(d, c)), f;
            })();
            let p = a.apply(d, c);
            return p === false && (p = l.apply(d, c)), p;
          };
        }
        t.hooks = r;
      } else "hooks" in t && delete t.hooks;
      if (n.walkTokens) {
        let r = this.defaults.walkTokens, s = n.walkTokens;
        t.walkTokens = function(o) {
          let a = [];
          return he(a, s.call(this, o)), r && he(a, r.call(this, o)), a;
        };
      } else "walkTokens" in t && delete t.walkTokens;
      this.defaults = { ...this.defaults, ...t };
    }), this;
  }
  setOptions(e) {
    return this.defaults = { ...this.defaults, ...e }, this;
  }
  lexer(e, n) {
    return q.lex(e, n ?? this.defaults);
  }
  parser(e, n) {
    return j.parse(e, n ?? this.defaults);
  }
  #t(e) {
    return (t, r) => {
      let s = { ...r }, o = { ...this.defaults, ...s }, a = this.#n(!!o.silent, !!o.async);
      if (this.defaults.async === true && s.async === false) return a(new Error("marked(): The async option was set to true by an extension. Remove async: false from the parse options object to return a Promise."));
      if (typeof t > "u" || t === null) return a(new Error("marked(): input parameter is undefined or null"));
      if (typeof t != "string") return a(new Error("marked(): input parameter is of type " + Object.prototype.toString.call(t) + ", string expected"));
      if (o.hooks && ((o.async || this.#e || o.hooks !== this.defaults.hooks) && Object.getPrototypeOf(o.hooks) === ne.prototype && (o.hooks = Object.assign(Object.create(ne.prototype), o.hooks)), o.hooks.options = o, o.hooks.block = e), o.async) return (async () => {
        let c = o.hooks ? await o.hooks.preprocess(t) : t, p = await (o.hooks ? await o.hooks.provideLexer(e) : e ? q.lex : q.lexInline)(c, o), f = o.hooks ? await o.hooks.processAllTokens(p) : p;
        o.walkTokens && await Promise.all(this.walkTokensWithExtensions(f, o.walkTokens, o.extensions));
        let h = await (o.hooks ? await o.hooks.provideParser(e) : e ? j.parse : j.parseInline)(f, o);
        return o.hooks ? await o.hooks.postprocess(h) : h;
      })().catch(a);
      let l = o.hooks;
      try {
        l && (this.#e++, t = l.preprocess(t));
        let d = (o.hooks ? o.hooks.provideLexer(e) : e ? q.lex : q.lexInline)(t, o);
        o.hooks && (d = o.hooks.processAllTokens(d)), o.walkTokens && this.walkTokensWithExtensions(d, o.walkTokens, o.extensions);
        let f = (o.hooks ? o.hooks.provideParser(e) : e ? j.parse : j.parseInline)(d, o);
        return o.hooks && (f = o.hooks.postprocess(f)), f;
      } catch (c) {
        return a(c);
      } finally {
        l && this.#e--;
      }
    };
  }
  #n(e, n) {
    return (t) => {
      let r = t instanceof Error ? t : new Error(String(t)), s = r.message + `
Please report this to https://github.com/markedjs/marked.`;
      if (e) {
        let o = "<p>An error occurred:</p><pre>" + N(s, true) + "</pre>";
        return n ? Promise.resolve(o) : o;
      }
      try {
        r.message = s;
      } catch {
      }
      if (n) return Promise.reject(r);
      throw r;
    };
  }
};
var be = new De();
function $(i2, e) {
  return be.parse(i2, e);
}
function Fs(i2, e) {
  return be.parseInline(i2, e);
}
$.options = $.setOptions = function(i2) {
  return be.setOptions(i2), $.defaults = be.defaults, ht($.defaults), $;
};
$.getDefaults = we;
$.defaults = W;
function js(...i2) {
  return be.use(...i2), $.defaults = be.defaults, ht($.defaults), $;
}
$.use = js;
$.walkTokens = function(i2, e) {
  return be.walkTokens(i2, e);
};
$.parseInline = Fs;
$.Parser = j;
$.parser = j.parse;
$.Renderer = oe;
$.TextRenderer = ce;
$.Lexer = q;
$.lexer = q.lex;
$.Tokenizer = z;
$.Hooks = ne;
$.parse = $;
var Ai = $.options;
var Ei = $.setOptions;
var $i = $.walkTokens;
var Mi = $.parseInline;
var Hi = j.parse;
var Di = q.lex;

// src/draw-notion.js
var IS_WEB = /^https?:\/\//i;
var IS_EMOJI = /\p{Extended_Pictographic}/u;
var AS = { b: "strong", i: "em", s: "del", u: "u", ul: "ul", ol: "ol", quote: "blockquote" };
function drawNotion({ name, attributes, body, tokens, title, header, rows }, draw2) {
  const inside = () => draw2.all(tokens);
  switch (name) {
    case "code":
    case "equation":
      return [element("code", { textContent: body })];
    case "br":
      return [element("br")];
    case "b":
    case "i":
    case "s":
    case "u":
    case "ul":
    case "quote":
      return [element(AS[name], {}, ...inside())];
    case "ol":
      return [element("ol", { type: { a: "a", i: "i" }[attributes.type] ?? "1" }, ...inside())];
    case "li":
      return [element("li", {}, ...inside())];
    case "todo":
      return [element("div", { className: "todo" }, checkbox(attributes.checked === "true"), element("div", {}, ...inside()))];
    case "span":
      return inside();
    case "p":
      return tokens.length > 0 ? [element("p", {}, ...inside())] : [];
    case "h1":
    case "h2":
    case "h3":
    case "h4":
      return [element(`h${Number(name[1]) + 2}`, {}, ...inside())];
    case "callout":
      return [drawCallout(attributes.icon, inside())];
    case "toggle":
      return [element("details", {}, element("summary", {}, ...draw2.all(title)), element("div", { className: "nested" }, ...inside()))];
    case "columns":
      return [element("div", { className: "side-by-side" }, ...inside())];
    case "table":
      return draw2.table({ header, rows });
    case "image":
      return draw2.image({ href: attributes.source ?? "", text: body });
    case "date":
      return [dateOf(attributes)];
    case "table-of-contents":
      return [];
    case "custom-block":
    case "unknown":
      return [quiet("(Only shown in Notion)")];
    default:
      return "source" in attributes || "url" in attributes ? drawReference(name, attributes, inside()) : drawBox(inside());
  }
}
var checkbox = (checked) => element("input", { type: "checkbox", checked, disabled: true });
var drawBox = (nodes) => [element("div", { className: "nested" }, ...nodes)];
function drawCallout(icon = "", nodes) {
  const picture = IS_EMOJI.test(icon) ? [element("span", { textContent: icon })] : [];
  return element("div", { className: "callout" }, ...picture, element("div", { className: "nested" }, ...nodes));
}
function drawReference(name, { source, url }, nodes) {
  if (name.startsWith("synced-block") || name.startsWith("meeting-notes")) return drawBox(nodes);
  const address2 = [url, source].find((one) => IS_WEB.test(one ?? ""));
  const words = nodes.length > 0 ? nodes : [address2 ?? `(${name.replaceAll(/[-_]/g, " ")})`];
  return address2 ? [newTab(address2, "", ...words)] : words;
}
function dateOf({ start = "", end, "start-time": startTime, "end-time": endTime }) {
  const from = [dayOf(start), startTime].filter(Boolean).join(" ");
  const to = [end && end !== start ? dayOf(end) : "", endTime].filter(Boolean).join(" ");
  return to ? `${from} to ${to}` : from;
}
function dayOf(text) {
  const day = /* @__PURE__ */ new Date(`${text}T00:00:00Z`);
  return Number.isNaN(day.getTime()) ? text : day.toLocaleDateString([], { dateStyle: "long", timeZone: "UTC" });
}

// src/notion-tags.js
var BOXES = ["callout", "toggle", "quote", "ul", "ol", "li", "todo", "columns", "column", "tabs", "tab", "mail", "synced-block", "synced-block-reference", "meeting-notes", "meeting-notes-section-notes", "meeting-notes-section-summary", "meeting-notes-section-transcript"];
var LINES = ["p", "h1", "h2", "h3", "h4"];
var REFERENCES = ["file", "pdf", "audio", "video", "bookmark", "embed", "page", "folder", "database", "external_object_instance", "mention", "link-preview", "unknown"];
var MARKS = ["b", "i", "s", "u", "span"];
var INLINE = [...MARKS, ...REFERENCES, "code", "br", "date", "image", "equation", "table-of-contents", "custom-block"];
var BLOCK = [...BOXES, ...LINES, "table"];
var ATTRIBUTES = String.raw`(?:\s(?:"[^"]*"|[^"<>])*)?`;
var opening = (names) => new RegExp(String.raw`^<(${names.join("|")})(${ATTRIBUTES})>`);
var IS_INLINE = opening(INLINE);
var IS_BLOCK = opening(BLOCK);
var NEXT_BLOCK = new RegExp(String.raw`\n[ \t]*(?:\n|(<(?:${BLOCK.join("|")})[\s/>]))`, "g");
var MAX_DEPTH = 50;
var MAX_FALSE_STARTS = 20;
var ESCAPED = String.raw`\\[\s\S]`;
var FENCED = String.raw`(\x60{3,})[\s\S]*?\1`;
var TICKED = String.raw`(?<!\x60)(\x60{1,2})(?!\x60)[^\n]*?[^\x60\n]\2(?!\x60)`;
var LITERAL = `${ESCAPED}|${FENCED}|${TICKED}|<code>[\\s\\S]*?</code>`;
var IS_EMPTY_LINE = /^<p\s*\/>$/;
var attributesOf = (text) => Object.fromEntries([...text.matchAll(/([\w-]+)="([^"]*)"/g)].map(([, name, value]) => [name, value]));
function tagAt(source, pattern) {
  const [start, name, inside = ""] = pattern.exec(source) ?? [];
  if (!start) return void 0;
  const tag = { name, attributes: attributesOf(inside), body: "", raw: start };
  if (inside.endsWith("/") || name === "br") return tag;
  const end = endOf(source, start.length, name);
  return end && { ...tag, body: source.slice(start.length, end.from), raw: source.slice(0, end.to) };
}
function partsOf(source, names) {
  const next = new RegExp(`<(${names})(${ATTRIBUTES})>`, "g");
  const parts = [];
  for (let found = next.exec(source); found; found = next.exec(source)) {
    const from = next.lastIndex;
    const isEmpty2 = found[2].endsWith("/");
    const end = isEmpty2 ? { from, to: from } : endOf(source, from, found[1]) ?? { from: source.length, to: source.length };
    parts.push(source.slice(from, end.from));
    next.lastIndex = end.to;
  }
  return parts;
}
function endOf(source, from, name) {
  const next = new RegExp(name === "code" ? "(</code>)" : `${LITERAL}|(</${name}>)|<${name}${ATTRIBUTES}>`, "g");
  next.lastIndex = from;
  let depth = 1;
  for (let found = next.exec(source); found; found = next.exec(source)) {
    if (found.at(-1)) depth -= 1;
    else if (found[0].startsWith(`<${name}`) && name !== "code" && !found[0].endsWith("/>")) depth += 1;
    if (depth > MAX_DEPTH) return void 0;
    if (depth === 0) return { from: found.index, to: next.lastIndex };
  }
  return void 0;
}
var inline = {
  name: "notionInline",
  level: "inline",
  tokenizer(source) {
    const tag = tagAt(source, IS_INLINE);
    if (!tag) return void 0;
    if (["code", "equation"].includes(tag.name)) return { type: "notion", ...tag, tokens: [] };
    const tokens = tag.name === "mention" ? [{ type: "text", raw: tag.body, text: tag.body }] : this.lexer.inlineTokens(tag.body);
    return { type: "notion", ...tag, tokens: tag.body ? tokens : [] };
  }
};
function nextBlock(source) {
  let tries = 0;
  for (const { 0: found, 1: start, index } of source.matchAll(NEXT_BLOCK)) {
    tries += 1;
    if (!start || tries > MAX_FALSE_STARTS) return void 0;
    if (tagAt(source.slice(index + found.length - start.length), IS_BLOCK)) return index;
  }
  return void 0;
}
var block = {
  name: "notionBlock",
  level: "block",
  start: nextBlock,
  tokenizer(source) {
    const margin = /^[ \t]*/.exec(source)[0];
    const tag = tagAt(source.slice(margin.length), IS_BLOCK);
    if (!tag) return void 0;
    const token = { type: "notion", ...tag, raw: margin + tag.raw };
    if (tag.name === "table") return { ...token, ...tableOf(tag, this.lexer) };
    if (LINES.includes(tag.name)) return { ...token, tokens: this.lexer.inlineTokens(tag.body.trim()) };
    const [title, ...rest] = tag.name === "toggle" ? tag.body.trim().split(/\n[ \t]*\n/) : [null, tag.body];
    return {
      ...token,
      ...title !== null && { title: this.lexer.inlineTokens(IS_EMPTY_LINE.test(title) ? "" : title) },
      tokens: this.lexer.blockTokens(rest.join("\n\n").trim(), [])
    };
  }
};
function tableOf({ body, attributes }, lexer) {
  const rows = partsOf(body, "tr").map(
    (row) => partsOf(row, "td|th").map((cell) => ({ tokens: lexer.inlineTokens(cell.trim()) }))
  );
  const hasHeader = attributes["header-row"] === "true";
  return { header: hasHeader ? rows[0] ?? [] : [], rows: hasHeader ? rows.slice(1) : rows };
}
var NOTION_TAGS = [inline, block];

// src/markdown.js
var parser = new De({
  gfm: true,
  breaks: true,
  // Notion ends a paragraph with one new line
  extensions: NOTION_TAGS,
  tokenizer: { html: () => void 0 }
  // Or a line with a tag would hide the markdown in it
});
var IS_WEB2 = /^https?:\/\//i;
var IS_SAFE_IMAGE = /^https:\/\//i;
var ENTITIES = { "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'", "&nbsp;": " " };
var decode = (text) => text.replace(/&(?:amp|lt|gt|quot|#39|nbsp);/g, (found) => ENTITIES[found]);
function drawMarkdown(text) {
  return element("div", { className: "written" }, ...drawOrShow(text));
}
function drawOrShow(text) {
  try {
    return drawAll(parser.lexer(text));
  } catch (error) {
    console.warn("Can't draw this markdown", error);
    return [element("p", { textContent: text })];
  }
}
var drawAll = (tokens = []) => tokens.flatMap(draw);
var wrap = (tag) => ({ tokens }) => [element(tag, {}, ...drawAll(tokens))];
var KINDS = {
  space: () => [],
  def: () => [],
  br: () => [element("br")],
  hr: () => [element("hr")],
  paragraph: wrap("p"),
  blockquote: wrap("blockquote"),
  strong: wrap("strong"),
  em: wrap("em"),
  del: wrap("del"),
  // The page has its own h1 and h2
  heading: ({ depth, tokens }) => [element(`h${Math.min(depth + 2, 6)}`, {}, ...drawAll(tokens))],
  code: ({ text }) => [element("pre", { tabIndex: 0 }, element("code", { textContent: text }))],
  codespan: ({ text }) => [element("code", { textContent: text })],
  checkbox: ({ checked }) => [element("input", { type: "checkbox", checked, disabled: true }), " "],
  list: drawList,
  table: drawTable,
  link: drawLink,
  image: drawImage,
  notion: (token) => drawNotion(token, { all: drawAll, image: drawImage, table: drawTable }),
  text: ({ text, tokens }) => tokens ? drawAll(tokens) : [decode(text)]
};
function draw(token) {
  const make = Object.hasOwn(KINDS, token.type) ? KINDS[token.type] : ({ text, raw }) => [text ?? raw];
  return make(token);
}
function drawList({ ordered, start, items }) {
  const drawn = items.map(({ task, tokens }) => element("li", { className: task ? "task" : "" }, ...drawAll(tokens)));
  return [element(ordered ? "ol" : "ul", ordered ? { start: Number(start) || 1 } : {}, ...drawn)];
}
function drawTable({ header, rows }) {
  const row = (tag) => (cells) => element("tr", {}, ...cells.map(({ tokens }) => element(tag, {}, ...drawAll(tokens))));
  const table = element(
    "table",
    {},
    ...header.length > 0 ? [element("thead", {}, row("th")(header))] : [],
    element("tbody", {}, ...rows.map(row("td")))
  );
  return [element("div", { className: "wide", tabIndex: 0 }, table)];
}
function drawLink({ href, tokens }) {
  if (!IS_WEB2.test(href)) return drawAll(tokens);
  return [newTab(href, "", ...drawAll(tokens))];
}
function isOurs(href) {
  const { hostname } = document.location;
  const domain = hostname.split(".").length > 2 ? hostname.slice(hostname.indexOf(".") + 1) : hostname;
  return `.${new URL(href).hostname}`.endsWith(`.${domain}`);
}
function drawImage({ href, text }) {
  const name = decode(text) || "Image";
  if (!IS_SAFE_IMAGE.test(href) || !URL.canParse(href)) return [name];
  if (isOurs(href)) return [newTab(href, name)];
  const image = element("img", { alt: name, loading: "lazy", referrerPolicy: "no-referrer", src: href });
  const link = newTab(href, image);
  image.addEventListener("error", () => link.replaceChildren(`${name} (the image can't be shown here)`));
  return [link];
}

// src/messages.js
var MAX_REPLY = 1900;
function messagesOf() {
  const list = element("div", { className: "messages" });
  const draw2 = drawer(list, (messages) => messages.length > 0 ? messages.map(drawMessage) : [quiet("No messages yet.")]);
  return {
    nodes: [element("section", {}, element("h3", { textContent: "Messages" }), list)],
    draw: (task) => draw2(task.messages)
  };
}
function drawMessage({ author, isAgent, writtenAt, text, parts = [] }) {
  const time = new Date(writtenAt).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  const className = isAgent ?? author === "Agent" ? "message" : "message mine";
  return element(
    "article",
    { className },
    element("p", { className: "by" }, element("strong", { textContent: author }), " ", quiet(time)),
    drawMarkdown(text ?? parts.map((part) => part.text).join(""))
    // An older server only has parts
  );
}
function replyOf({ kept, setDraft, send }) {
  let task = null;
  const box = element("textarea", { rows: 1, placeholder: "Reply to the agent", attributes: { "aria-label": "Reply" } });
  const hint = element("p", { className: "quiet" });
  const post = () => {
    const { reply, after = task.messages.at(-1)?.id ?? null } = kept.draft;
    kept.draft = { ...kept.draft, after };
    send({ do: "reply", text: reply, after }, withoutReply);
  };
  const submit = button("Send", post, "primary");
  box.addEventListener("input", () => {
    const { reply = "", after } = kept.draft;
    const isSame2 = box.value.trim() === reply.trim();
    setDraft({ ...withoutReply(kept.draft), reply: box.value, ...isSame2 && { after } });
  });
  box.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !submit.disabled) post();
  });
  const bar = element("div", { className: "bar reply" }, box, submit, hint);
  return {
    bar,
    draw(next) {
      task = next;
      const reply = kept.draft.reply ?? "";
      bar.hidden = changesOf(kept.draft, task) !== null;
      box.hidden = !task.reply.isOpen;
      submit.hidden = !task.reply.isOpen;
      box.readOnly = kept.isBusy;
      setValue(box, reply);
      const problemNow = excess(reply, MAX_REPLY);
      hint.textContent = problemNow || task.reply.hint;
      submit.disabled = !task.reply.isOpen || kept.isBusy || reply.trim() === "" || problemNow !== "";
    }
  };
}

// src/status.js
function statusMenu(choose) {
  const now = element("button", { type: "button", className: "status", attributes: { "aria-haspopup": "menu", "aria-expanded": "false" } });
  const menu = element("div", { className: "menu", hidden: true, attributes: { role: "menu", "aria-label": "Change status" } });
  const node = element("div", { className: "status-menu" }, now, menu);
  const items = () => [...menu.children];
  const toggle = (isOpen, isBack = true) => {
    if (menu.hidden === !isOpen) return;
    menu.hidden = !isOpen;
    now.setAttribute("aria-expanded", String(isOpen));
    if (isOpen) (items().find((item) => item.ariaChecked === "true") ?? items()[0]).focus();
    else if (isBack) now.focus();
  };
  const outside = (event) => {
    if (!node.contains(event.target)) toggle(false, false);
  };
  now.addEventListener("click", () => toggle(menu.hidden));
  node.addEventListener("focusout", ({ relatedTarget }) => {
    if (relatedTarget && !node.contains(relatedTarget)) toggle(false, false);
  });
  node.addEventListener("keydown", (event) => {
    const at2 = items().indexOf(document.activeElement);
    const last = items().length - 1;
    const goal = { ArrowDown: at2 === last ? 0 : at2 + 1, ArrowUp: at2 <= 0 ? last : at2 - 1, Home: 0, End: last }[event.key];
    if (event.key === "Escape" && !menu.hidden) {
      event.preventDefault();
      toggle(false);
    } else if (goal !== void 0) {
      event.preventDefault();
      if (menu.hidden) toggle(true);
      else items()[goal].focus();
    }
  });
  document.addEventListener("pointerdown", outside);
  const drawNow = drawer(now, (status) => [drawGlyph(toneOf(status)), status || "No status", drawIcon("down")]);
  const drawItems = drawer(
    menu,
    (status, statuses, hints) => statuses.map((name) => {
      const isNow = name === status;
      const attributes = { role: "menuitemradio", "aria-checked": String(isNow) };
      const words = element("span", {}, name, ...hints[name] && !isNow ? [element("small", { textContent: hints[name] })] : []);
      const item = element("button", { type: "button", tabIndex: -1, attributes }, drawGlyph(toneOf(name)), words);
      item.ariaChecked = String(isNow);
      item.addEventListener("click", () => {
        toggle(false);
        if (!isNow) choose(name);
      });
      return item;
    })
  );
  return {
    node,
    draw({ status, statuses, statusHints = {} }, isLocked) {
      drawNow(status);
      drawItems(status, statuses, statusHints);
      now.disabled = isLocked;
      if (isLocked) toggle(false, false);
    },
    stop: () => document.removeEventListener("pointerdown", outside)
  };
}

// src/words.js
var MAX_TITLE = 200;
var IS_IMAGE_LINK = /^https:\/\/\S+$/;
function wordsOf({ kept, setDraft, send }) {
  let task = null;
  const title = element("textarea", { className: "title", rows: 1, attributes: { "aria-label": "Title" } });
  const titleHint = element("p", { className: "quiet" });
  const conflict = element("div");
  const type = (typed) => {
    const now = { title: task.title, text: task.text };
    const base = changesOf(kept.draft, task) ? kept.draft.base ?? now : now;
    const draft = { ...kept.draft, ...typed, base };
    const isUntouched = (draft.title ?? task.title) === task.title && (draft.text ?? task.text) === task.text;
    setDraft(isUntouched ? withoutEdit(draft) : draft);
  };
  title.addEventListener("input", () => type({ title: title.value.replaceAll("\n", " ") }));
  title.addEventListener("keydown", (event) => {
    if (event.key === "Enter") event.preventDefault();
  });
  const description = descriptionOf(kept, type);
  const save = async () => {
    const changes = changesOf(kept.draft, task);
    const from = kept.draft.base;
    const finish = (draft) => {
      kept.isEditing = false;
      return withoutEdit(draft);
    };
    const answer = await send({ do: "save", version: task.version, ...changes }, finish);
    const newer = answer.task;
    if (newer && newer.title === from.title && newer.text === from.text) {
      await send({ do: "save", version: newer.version, ...changes }, finish);
    }
  };
  const saveButton = button("Save", save, "primary");
  const discard = button("Discard", () => {
    kept.isEditing = false;
    setDraft(withoutEdit(kept.draft));
  });
  const bar = element("div", { className: "bar" }, element("p", { textContent: "You have unsaved changes." }), discard, saveButton);
  const drawConflict = drawer(conflict, (newer) => newer ? [drawClash(newer, kept, setDraft)] : []);
  return {
    heading: [title, titleHint, conflict],
    nodes: [description.node],
    bar,
    draw(next) {
      task = next;
      const { draft, isBusy } = kept;
      const changes = changesOf(draft, task);
      const isClash = changes !== null && isOutdated(draft, task);
      setValue(title, draft.title ?? task.title);
      title.readOnly = isBusy;
      titleHint.textContent = excess(title.value, MAX_TITLE);
      description.draw(task);
      drawConflict(isClash ? { title: task.title, text: task.text, readOnlyText: task.readOnlyText } : null);
      bar.hidden = changes === null;
      discard.disabled = isBusy;
      saveButton.disabled = changes === null || isClash || isBusy || titleHint.textContent !== "";
    }
  };
}
var withoutKeys = (text) => text.replace(/\?[^\s)>]*X-Amz-[^\s)>]*/g, "");
function descriptionOf(kept, type) {
  let task = null;
  let shown = "";
  const read = element("div");
  const field = element("textarea", { className: "source-text", attributes: { "aria-label": "Description, as markdown" } });
  const note = element("p", { className: "quiet" });
  const edit = button("Edit", () => {
    kept.isEditing = !kept.isEditing;
    kept.redraw();
    if (kept.isEditing) field.focus();
  });
  const image = button("Add an image", () => {
    form.hidden = !form.hidden;
    if (!form.hidden) form.querySelector("input").focus();
  });
  const insert = (markdown) => {
    const { selectionEnd: at2, value } = field;
    const [before, after] = [value.slice(0, at2).trimEnd(), value.slice(at2).trimStart()];
    type({ text: [before, markdown, after].filter(Boolean).join("\n\n") });
    field.focus();
  };
  const form = imageForm(insert);
  field.addEventListener("input", () => {
    fit(field);
    type({ text: field.value });
  });
  const drawRead = drawer(
    read,
    (text) => text ? [drawMarkdown(text)] : [quiet("No description yet.")]
  );
  const heading = element("h3", { textContent: "Description" });
  const node = element("section", { className: "description" }, element("div", { className: "row" }, heading, image, edit), form, field, read, note);
  return {
    node,
    draw(next) {
      task = next;
      const canEdit = task.text !== null;
      const text = kept.draft.text ?? task.text ?? task.readOnlyText ?? "";
      const isEditing = canEdit && Boolean(kept.isEditing);
      field.hidden = !isEditing;
      field.readOnly = kept.isBusy;
      read.hidden = isEditing;
      image.hidden = !isEditing;
      if (!isEditing) form.hidden = true;
      edit.hidden = !canEdit;
      edit.textContent = isEditing ? "Preview" : "Edit";
      note.textContent = canEdit ? "" : "This text can't be edited here. Edit it in Notion.";
      if (isEditing) setValue(field, text);
      if (withoutKeys(text) !== withoutKeys(shown)) shown = text;
      drawRead(shown);
    }
  };
}
function imageForm(insert) {
  const link = element("input", { type: "url", placeholder: "https://…" });
  const name = element("input", { type: "text", placeholder: "The menu, half open" });
  const hint = element("p", { className: "quiet", attributes: { role: "status" } });
  const add = button("Add", () => {
  }, "primary");
  add.type = "submit";
  const form = element("form", { className: "image-form", noValidate: true, hidden: true }, labelled("Link to the image", link), labelled("What it shows", name), add, hint);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const address2 = link.value.trim();
    hint.textContent = IS_IMAGE_LINK.test(address2) ? "" : "The link must start with https:// and have no spaces.";
    if (hint.textContent) return;
    insert(`![${name.value.trim().replace(/[[\]]/g, "") || "Image"}](<${address2}>)`);
    link.value = "";
    name.value = "";
    form.hidden = true;
  });
  return form;
}
function drawClash(newer, kept, setDraft) {
  const isLocked = newer.text === null && kept.draft.text !== void 0;
  const choice = (name, draft) => button(name, () => setDraft(draft(kept.draft)));
  return element(
    "section",
    { className: "clash", attributes: { "aria-label": "The new version" } },
    element("p", {
      attributes: { role: "alert" },
      textContent: "This task changed in Notion while you were editing. Your text is still here."
    }),
    quiet("The new version:"),
    element("strong", { textContent: newer.title }),
    drawMarkdown(newer.text ?? newer.readOnlyText ?? ""),
    ...isLocked ? [quiet("The new text can only be edited in Notion. Copy yours if you still need it.")] : [],
    element(
      "div",
      { className: "actions" },
      ...isLocked ? [] : [choice("Use mine", ({ ...draft }) => ({ ...draft, base: { title: newer.title, text: newer.text } }))],
      choice("Use the new one", (draft) => {
        kept.isEditing = false;
        return withoutEdit(draft);
      })
    )
  );
}

// src/task.js
function openTask(root, id, memory, { ask: ask2, address: address2, navigate }, board) {
  const leave = () => navigate(address2(null));
  const kept = memory.tasks.get(id) ?? { draft: EMPTY, isEditing: false, isBusy: false, refusal: null, redraw() {
  } };
  memory.tasks.set(id, kept);
  const setDraft = (draft) => {
    kept.draft = draft;
    fresh.draw();
  };
  const run = async (request) => {
    kept.isBusy = true;
    kept.refusal = null;
    kept.redraw();
    const answer = await fresh.change(() => ask2({ ...request, id }));
    const task = answer.ok ?? answer.task;
    const isClash = task && changesOf(kept.draft, task) && isOutdated(kept.draft, task);
    const isDone = request.do === "save" && !("pullRequest" in request) && task && isSaved(kept.draft, task);
    kept.isBusy = false;
    kept.refusal = "ok" in answer || isClash || isDone ? null : answer;
    return isDone ? { ok: task } : answer;
  };
  const send = async (request, finish) => {
    const answer = await run(request);
    if ("ok" in answer) kept.draft = finish(kept.draft);
    kept.redraw(answer.ok ?? answer.task);
    if ("ok" in answer) board.refresh();
    return answer;
  };
  const saveLink = async (version, pullRequest) => {
    const answer = await send({ do: "save", version, pullRequest }, (draft) => draft);
    kept.refusal = null;
    kept.redraw();
    return answer;
  };
  const archive = async (task, isArchived) => {
    const answer = await run({ do: "archive", isArchived });
    if ("ok" in answer && isArchived) {
      board.archived(task);
      if (memory.open && [id, null].includes(memory.open.task)) leave();
      return;
    }
    kept.redraw();
    const refreshBoard = "ok" in answer ? board.restored(id) : board.refresh();
    await Promise.all([fresh.refresh(), refreshBoard]);
  };
  const page = drawWindow({ root, kept, memory, setDraft, send, saveLink, archive, leave });
  const fresh = keepFresh(
    () => ask2({ do: "read", id }),
    page.draw,
    (task) => {
      kept.refusal = unlessSignedOut(kept.refusal);
      if (isSaved(kept.draft, task)) kept.draft = withoutEdit(kept.draft);
    }
  );
  kept.redraw = (task) => {
    if (task) fresh.show(task);
    else fresh.draw();
  };
  fresh.draw();
  return () => {
    fresh.stop();
    page.stop();
    kept.redraw = () => {
    };
  };
}
function drawWindow({ root, kept, memory, setDraft, send, saveLink, archive, leave }) {
  let task = null;
  const status = statusMenu((name) => send({ do: "save", version: task.version, status: name }, (draft) => draft));
  const trouble = element("div");
  const showTrouble = drawer(trouble, drawTrouble);
  const waiting = element("p", { className: "waiting" });
  const tools = { kept, setDraft, send };
  const [words, messages, approve, reply] = [wordsOf(tools), messagesOf(), approveOf(tools), replyOf(tools)];
  const facts = factsOf(root, (link) => saveLink(task.version, link));
  const main = element("div", { className: "main" }, ...words.nodes, ...messages.nodes);
  const body = element("div", { className: "body" }, element("div", { className: "heading-row" }, ...words.heading), facts.node, main);
  const foot = element("footer", {}, words.bar, approve.bar, reply.bar);
  const size = iconButton("", "expand", () => {
    memory.isWide = !memory.isWide;
    setSize();
  });
  const put = iconButton("Archive", "archive", () => archive(task, true));
  const banner = element(
    "div",
    { className: "banner" },
    element("p", { textContent: "This task is archived. Agents don't take it." }),
    button("Restore", () => archive(task, false))
  );
  const head = element("header", {}, status.node, element("span", { className: "space" }), put, size, iconButton("Close", "close", leave));
  const dialog = openDialog(root, "Task", "task", leave, head, banner, trouble, waiting, body, foot);
  const setSize = () => {
    dialog.toggleAttribute("data-wide", memory.isWide);
    rename(size, memory.isWide ? "Exit full screen" : "Full screen");
    size.replaceChildren(drawIcon(memory.isWide ? "shrink" : "expand"));
    if (task) for (const part of [words, reply]) part.draw(task);
  };
  setSize();
  const draw2 = ({ value, at: at2, trouble: now }) => {
    task = value;
    showTrouble(...troubleNow(kept.refusal, now, at2));
    for (const part of [status.node, body, foot]) part.hidden = !task;
    banner.hidden = !task?.isArchived;
    put.hidden = !task || task.isArchived;
    if (!task) {
      const typed = [kept.draft.title, kept.draft.text, kept.draft.reply].filter(Boolean);
      waiting.textContent = now ? typed.join("\n\n") : "Loading the task…";
      return;
    }
    waiting.textContent = "";
    dialog.setAttribute("aria-label", task.title);
    const isUnsaved = changesOf(kept.draft, task) !== null;
    put.disabled = kept.isBusy || isUnsaved || !task.canArchive;
    rename(put, task.archiveHint || "Archive");
    status.draw(task, kept.isBusy || isUnsaved || task.isArchived);
    for (const part of [words, messages, approve, reply]) part.draw(task);
    facts.draw(task, kept.isBusy);
  };
  return { draw: draw2, stop: status.stop };
}

// src/page.js
var newMemory = () => ({ tasks: /* @__PURE__ */ new Map(), list: null, column: null, isWide: false, notice: null, lastTask: null, open: null });
function openPage({ container, task, memory, ...app }) {
  const page = { task };
  memory.open = page;
  const root = element("div", { className: "task-board" });
  container.append(root);
  const board = openBoard(root, memory, app);
  const stopTask = task ? openTask(root, task, memory, app, board) : null;
  if (!task && memory.lastTask) board.focusCard(memory.lastTask);
  memory.lastTask = task;
  return () => {
    if (memory.open === page) memory.open = null;
    stopTask?.();
    board.stop();
    root.remove();
  };
}

// src/styles.css
var styles_default = `/* OpenHands' own styles reach this page too. Don't use a class name it styles, such as prose or heading. */
/* OpenHands' own colours, with a fallback for each. Only "yours" is strong, because
   it is what the owner came for. */
.task-board {
  --ink: var(--oh-foreground, #eef2f7);
  --strong: var(--oh-contrast, #fff);
  --muted: var(--oh-muted, #a3b0c4);
  --ground: var(--oh-background, #181b23);
  --raised: var(--oh-color-base-secondary, #21252f);
  --hover: var(--oh-surface-raised, #2c313f);
  --line: var(--oh-border-subtle, #383f50);
  --edge: var(--oh-border, #4b5468);
  --yours: var(--board-yours, #f0b04a);
  --working: var(--board-working, #7eb0ff);
  --done: var(--board-done, #72c69a);
  container-type: inline-size;
  padding: 1.25rem;
  color: var(--ink);
  font-size: 0.875rem;
  line-height: 1.5;
}
.task-board :is(*, *::before, *::after) { box-sizing: border-box; }
.task-board :is(h1, h2, h3, h4, h5, h6, p, dl, dd, figure) { margin: 0; }
.task-board :is(h1, h2, h3, h4, h5, h6) { color: var(--strong); font-weight: 600; }
.task-board [hidden] { display: none !important; }
.task-board :is(p, div, dl):empty { display: none; }
.task-board a { color: var(--strong); text-underline-offset: 3px; text-decoration: underline; text-decoration-color: var(--edge); }
.task-board a:hover { text-decoration-color: currentColor; }
.task-board :is(a, input, select, textarea, button, summary, pre, .wide):focus-visible { outline: 2px solid var(--oh-focus, #fff); outline-offset: 2px; }
.task-board .quiet { color: var(--muted); font-size: 0.8125rem; font-weight: 400; }
.task-board .trouble { padding: 0.75rem 1rem; border-radius: 8px; background: color-mix(in srgb, var(--oh-danger, #e76a5e) 16%, transparent); overflow-wrap: anywhere; }

/* Icons */
.task-board svg { flex: none; display: inline-block; vertical-align: -0.125rem; width: 1rem; height: 1rem; fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
.task-board a > svg.line { vertical-align: -0.0625rem; width: 0.75rem; height: 0.75rem; margin-left: 0.375rem; color: var(--muted); }
.task-board .glyph { color: var(--muted); }
.task-board .glyph .solid { fill: currentColor; }
.task-board .glyph .cut { stroke: var(--ground); }
.task-board .glyph.next { color: var(--ink); }
.task-board .glyph.working { color: var(--working); }
.task-board .glyph.working .solid { stroke: none; }
.task-board .glyph.yours { color: var(--yours); }
.task-board .glyph.done { color: var(--done); }

/* Fields and buttons */
.task-board :is(input, textarea) { width: 100%; padding: 0.5rem 0.75rem; border: 1px solid var(--edge); border-radius: 8px; background: var(--ground); color: var(--strong); font: inherit; }
.task-board ::placeholder { color: var(--muted); opacity: 1; }
.task-board textarea { display: block; overflow: hidden; resize: none; }
.task-board button { display: inline-flex; align-items: center; justify-content: center; gap: 0.5rem; min-height: 2.25rem; padding: 0.375rem 0.875rem; border: 1px solid var(--edge); border-radius: 8px; background: transparent; color: var(--strong); font: inherit; font-weight: 500; white-space: nowrap; cursor: pointer; }
.task-board button:hover:not(:disabled) { background: var(--hover); }
.task-board button.primary { border-color: transparent; background: var(--oh-color-primary, #fff); color: var(--oh-accent-foreground, #0b0e14); }
.task-board button.primary:hover:not(:disabled) { background: color-mix(in srgb, var(--oh-color-primary, #fff) 86%, var(--ground)); }
.task-board button.icon { width: 2.25rem; padding: 0; border-color: transparent; color: var(--muted); }
.task-board button.icon:hover { color: var(--strong); }
.task-board button:disabled { cursor: not-allowed; opacity: 0.45; }
.task-board .labelled { display: grid; gap: 0.375rem; }
.task-board .labelled label { color: var(--strong); font-weight: 500; }
.task-board .actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 0.5rem; }
.task-board .tag { display: inline-block; padding: 0 0.5rem; border-radius: 4px; background: var(--hover); color: var(--ink); font-size: 0.75rem; line-height: 1.25rem; }

/* The board */
.task-board .jump { min-height: 2rem; padding-block: 0.125rem; border-color: color-mix(in srgb, var(--yours) 45%, transparent); color: var(--yours); }
@container (width >= 58rem) { .task-board .jump { display: none; } }
.task-board .top { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 1rem; margin-bottom: 1.25rem; }
.task-board .top h1 { font-size: 1.375rem; line-height: 1.75rem; letter-spacing: -0.01em; }
.task-board :is(.tools, .source) { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; }
.task-board .tools { margin-left: auto; }
.task-board .source a { margin-right: 0.25rem; }
.task-board .tools button { min-height: 2rem; padding-block: 0.125rem; }
.task-board .projects { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 1.5rem; margin: -0.5rem 0 1.25rem; }
.task-board .projects > div { display: flex; align-items: center; gap: 0.5rem; }
.task-board .projects button { min-height: 2rem; padding-block: 0.125rem; }
.task-board select { max-width: 16rem; min-height: 2rem; padding: 0.125rem 0.5rem; border: 1px solid var(--edge); border-radius: 8px; background: var(--ground); color: var(--strong); font: inherit; }
.task-board > div > .trouble { margin-bottom: 1.25rem; }
.task-board .columns { display: grid; grid-auto-columns: minmax(10.5rem, 1fr); grid-auto-flow: column; align-items: start; gap: 0.75rem; margin-inline: -1.25rem; padding: 0.125rem 1.25rem 1rem; overflow-x: auto; scroll-padding-inline: 1.25rem; scroll-snap-type: x proximity; }
.task-board .columns section { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; gap: 0.5rem; min-height: 9rem; padding: 0.625rem; border-radius: 12px; background: color-mix(in srgb, var(--raised) 45%, transparent); scroll-snap-align: start; }
.task-board .columns h2 { display: flex; align-items: center; gap: 0.5rem; padding: 0.125rem 0.25rem 0.25rem; font-size: 0.875rem; }
.task-board .columns section.yours { background: color-mix(in srgb, var(--yours) 13%, transparent); }
.task-board .columns section[data-accepts] { outline: 2px dashed var(--muted); outline-offset: -2px; }
.task-board .card { display: grid; gap: 0.5rem; padding: 0.75rem; border: 1px solid var(--line); border-radius: 8px; background: var(--raised); text-decoration: none; overflow-wrap: anywhere; cursor: grab; }
.task-board .card:hover { border-color: var(--edge); background: var(--hover); }
.task-board .card:active { cursor: grabbing; }
.task-board .card .name { font-weight: 500; }
.task-board .card .details { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.5rem; }
.task-board .card .task-id { color: var(--muted); font-size: 0.8125rem; font-variant-numeric: tabular-nums; white-space: nowrap; }
.task-board .card .note { color: var(--muted); font-size: 0.8125rem; }
.task-board .yours .card { border-color: color-mix(in srgb, var(--yours) 38%, transparent); }
.task-board .yours .card .note { color: var(--yours); font-weight: 500; }

.task-board .slot { position: relative; display: grid; grid-template-columns: minmax(0, 1fr); }
.task-board .slot .icon { position: absolute; top: 0.375rem; right: 0.375rem; width: 2rem; min-height: 2rem; background: var(--hover); opacity: 0; }
.task-board .slot:is(:hover, :focus-within) .icon { opacity: 1; }
/* On a wide screen, its heading says 0 */
.task-board .nothing { display: none; }
.task-board .tabs { display: none; }
/* Nobody could see it before touching it. The task has the same button */
@media (hover: none) { .task-board .slot .icon { display: none; } }
.task-board .notice { position: fixed; z-index: 1; right: 0; bottom: 1.5rem; left: 0; display: flex; align-items: center; gap: 1rem; width: fit-content; max-width: min(32rem, calc(100vw - 2rem)); margin-inline: auto; padding: 0.5rem 0.5rem 0.5rem 1rem; border: 1px solid var(--edge); border-radius: 10px; background: var(--raised); box-shadow: 0 0.75rem 2rem rgb(0 0 0 / 0.45); }
.task-board .notice span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.task-board .notice strong { color: var(--strong); font-weight: 600; }

/* Windows */
.task-board dialog { display: flex; flex-direction: column; width: min(64rem, calc(100vw - 3rem)); max-width: none; height: min(52rem, calc(100dvh - 4rem)); max-height: none; margin: auto; padding: 0; overflow: hidden; border: 1px solid var(--line); border-radius: 14px; background: var(--ground); color: var(--ink); box-shadow: 0 1.5rem 4rem rgb(0 0 0 / 0.5); container-type: inline-size; }
.task-board dialog:focus { outline: none; }
.task-board dialog::backdrop { background: rgb(5 7 11 / 0.65); }
.task-board dialog > header { display: flex; align-items: center; gap: 0.25rem; padding: 0.625rem 0.75rem 0.625rem 1.5rem; border-bottom: 1px solid var(--line); }
.task-board dialog > header h2 { flex: 1; font-size: 1rem; }
.task-board .space { flex: 1; }
.task-board dialog > div > .trouble { margin: 1rem 1.5rem 0; }
.task-board dialog .waiting { padding: 1.5rem; color: var(--muted); white-space: pre-wrap; }
.task-board dialog[data-wide] { width: 100vw; height: 100dvh; border: 0; border-radius: 0; }
.task-board dialog.small { width: min(32rem, calc(100vw - 2rem)); height: fit-content; }
.task-board dialog.small form { display: grid; gap: 1rem; padding: 1.25rem 1.5rem 1.5rem; }

.task-board .archive-body { display: grid; gap: 0.75rem; padding: 1rem 1.5rem 1.5rem; overflow-y: auto; }
.task-board .archive { display: grid; margin: 0; padding: 0; list-style: none; }
.task-board .archive li { display: flex; align-items: center; gap: 0.75rem; padding: 0.625rem 0; border-top: 1px solid var(--line); }
.task-board .archive li div { flex: 1; display: grid; overflow-wrap: anywhere; }
.task-board .banner { display: flex; align-items: center; gap: 1rem; padding: 0.625rem 1.5rem; border-bottom: 1px solid var(--line); background: var(--raised); }
.task-board .banner p { flex: 1; }

/* The status menu */
.task-board .status-menu { position: relative; margin-left: -0.625rem; }
.task-board .status { padding-inline: 0.625rem; border-color: transparent; }
.task-board .status:is(:hover, [aria-expanded="true"]) { background: var(--hover); }
.task-board .status .line { color: var(--muted); }
.task-board .menu { position: absolute; z-index: 1; top: calc(100% + 0.25rem); left: 0; display: grid; min-width: 15rem; padding: 0.25rem; border: 1px solid var(--edge); border-radius: 10px; background: var(--raised); box-shadow: 0 0.75rem 2rem rgb(0 0 0 / 0.45); }
.task-board .menu button { justify-content: flex-start; align-items: flex-start; min-height: 2.5rem; padding: 0.5rem 0.625rem; border: 0; border-radius: 7px; font-weight: 400; text-align: left; white-space: normal; }
.task-board .menu button:focus { background: var(--hover); outline: none; }
.task-board .menu button[aria-checked="true"] { font-weight: 600; }
.task-board .menu .glyph { margin-top: 0.1875rem; }
.task-board .menu small { display: block; color: var(--muted); font-size: 0.8125rem; }

/* One task */
.task-board .body { flex: 1; display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; min-height: 0; overflow-y: auto; overscroll-behavior: contain; }
.task-board .main { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; gap: 1.5rem; padding: 0 1.5rem 2rem; }
.task-board .heading-row { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.5rem; padding: 1.25rem 1.5rem 1rem; }
.task-board dialog[data-wide] > :is(header, .banner, .body, footer) { padding-inline: max(0px, calc((100% - 70rem) / 2)); }
.task-board dialog.task[data-wide] > header { padding-left: calc(max(0px, (100% - 70rem) / 2) + 1.5rem); padding-right: calc(max(0px, (100% - 70rem) / 2) + 0.75rem); }
.task-board textarea.title { width: calc(100% + 1rem); margin-inline: -0.5rem; padding: 0.25rem 0.5rem; border-color: transparent; background: transparent; font-size: 1.375rem; font-weight: 600; line-height: 1.3; letter-spacing: -0.01em; }
.task-board textarea.title:hover { background: var(--raised); }
.task-board textarea.title:focus { border-color: var(--edge); background: var(--ground); }
.task-board .main section { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.75rem; }
.task-board .main section > h3, .task-board .row h3 { font-size: 0.9375rem; }
.task-board .row { display: flex; align-items: center; gap: 0.5rem; min-height: 2rem; }
.task-board .row h3 { flex: 1; }
.task-board .row button { min-height: 2rem; padding-block: 0.125rem; }
.task-board .source-text { min-height: 8rem; line-height: 1.6; }
.task-board .image-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr)); align-items: end; gap: 0.75rem; padding: 1rem; border-radius: 10px; background: var(--raised); }
.task-board .image-form button { justify-self: start; }
.task-board .image-form .quiet { grid-column: 1 / -1; }
.task-board .clash { display: grid; gap: 0.75rem; padding: 1rem; border-radius: 10px; background: color-mix(in srgb, var(--yours) 13%, transparent); }
.task-board .messages { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.75rem; }
.task-board .message { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.375rem; padding: 0.75rem 1rem 0.875rem; border-radius: 4px 12px 12px; background: var(--raised); }
.task-board .message.mine { margin-left: 2.5rem; border-radius: 12px 4px 12px 12px; background: var(--hover); }
.task-board .message .by { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 0.5rem; }
.task-board aside { display: grid; align-content: start; gap: 1.25rem; padding: 0 1.5rem 1.5rem; }
.task-board aside .change-link { min-height: 2rem; margin-top: 0.75rem; padding-block: 0.125rem; }
.task-board aside .links { display: flex; flex-wrap: wrap; gap: 0.5rem 1.25rem; }
.task-board aside dl { display: grid; grid-template-columns: minmax(5rem, auto) minmax(0, 1fr); gap: 0.5rem 1rem; }
.task-board aside dl > div { display: contents; }
.task-board aside dt { color: var(--muted); }
.task-board aside dd { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.375rem; overflow-wrap: anywhere; }
.task-board dialog > footer { border-top: 1px solid var(--line); background: var(--ground); }
.task-board .bar { display: flex; align-items: center; gap: 0.5rem; padding: 0.75rem 1.5rem; }
.task-board .bar p { flex: 1; }
.task-board .bar.reply { flex-wrap: wrap; align-items: flex-end; }
.task-board .bar.reply button { min-height: 2.4375rem; }
.task-board .bar.reply textarea { flex: 1; min-height: 2.4375rem; max-height: 14rem; overflow-y: auto; }
.task-board .bar.reply p { flex-basis: 100%; }
@container (width >= 46rem) {
  .task-board .body { grid-template: auto 1fr / minmax(0, 1fr) 18rem; }
  .task-board .main { grid-area: 2 / 1; }
  .task-board aside { grid-area: 1 / 2 / 3 / 3; padding: 1.5rem 1.5rem 1.5rem 0.75rem; }
}
@container (width < 36rem) {
  .task-board .message.mine { margin-left: 1rem; }
}
@media (width < 40rem) {
  .task-board { padding: 1rem; }
  .task-board dialog.task { width: 100vw; height: 100dvh; border: 0; border-radius: 0; }
  .task-board dialog.task > header [title*="ull screen"] { display: none; }
  .task-board dialog > header, .task-board .bar { padding-left: 1rem; padding-right: 0.75rem; }
  .task-board :is(.main, .heading-row, aside) { padding-inline: 1rem; }
  .task-board :is(input, select, textarea:not(.title)) { font-size: 1rem; }
}

/* A finger needs more room than a mouse */
@media (pointer: coarse) {
  .task-board :is(button, select, .tools button, .projects button, .row button, .jump, .bar.reply button, .bar.reply textarea) { min-height: 2.75rem; }
  .task-board :is(input:not([type="checkbox"]), textarea.title) { min-height: 2.75rem; }
  .task-board button.icon { width: 2.75rem; }
  .task-board :is(aside .links, .source, .archive li) a { padding-block: 0.75rem; }
  .task-board aside .links { row-gap: 0; margin-block: -0.75rem; }
  .task-board .written summary { padding-block: 0.625rem; }
}

/* Too narrow for columns side by side: one at a time, with tabs to choose */
@container (width < 40rem) {
  .task-board .jump { display: none; }
  .task-board .top { gap: 0 0.75rem; margin-bottom: 0.5rem; }
  .task-board .tools { flex: 1 0 100%; gap: 0; min-width: 0; }
  .task-board :is(.tools, .projects) button { padding-inline: 0.625rem; border-color: transparent; color: var(--muted); }
  .task-board .tools > button { margin-right: -0.625rem; }
  .task-board .source { flex: 1 0 100%; flex-wrap: nowrap; gap: 0; min-width: 0; }
  .task-board .source :is(a, .quiet) { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .task-board .tabs { position: sticky; z-index: 1; top: 0; display: grid; grid-auto-columns: minmax(0, 1fr); grid-auto-flow: column; gap: 0.25rem; margin-bottom: 0.25rem; padding-block: 0.5rem; background: var(--ground); }
  .task-board .tabs button { display: flex; flex-direction: column-reverse; justify-content: flex-end; gap: 0.125rem; min-height: 3.25rem; padding: 0.4375rem 0; border-color: transparent; color: var(--muted); font-size: 0.6875rem; line-height: 1.2; white-space: normal; }
  .task-board .tabs .count { display: flex; align-items: center; gap: 0.25rem; color: var(--ink); font-size: 0.875rem; line-height: 1.25rem; font-variant-numeric: tabular-nums; }
  .task-board .tabs button[aria-pressed="true"] { background: var(--hover); color: var(--strong); }
  .task-board .tabs button[data-tone="yours"][aria-pressed="true"] { background: color-mix(in srgb, var(--yours) 20%, var(--ground)); }
  .task-board .tabs button[data-accepts] { outline: 2px dashed var(--muted); outline-offset: -2px; }
  .task-board .columns { display: block; margin: 0; padding: 0 0 1rem; overflow: visible; }
  .task-board .columns section:not([data-shown]) { display: none; }
  .task-board .columns section, .task-board .columns section.yours { min-height: 0; padding: 0; border-radius: 0; background: none; }
  /* The tab says the same. Screen readers still get the heading */
  .task-board .columns h2 { position: absolute; width: 1px; height: 1px; padding: 0; overflow: hidden; clip-path: inset(50%); }
  .task-board .nothing { display: block; padding: 2.5rem 1rem; text-align: center; }
  /* Room for the tabs above a card that gets the keyboard */
  .task-board .card { padding: 0.875rem 1rem; scroll-margin-top: 5.75rem; }
  .task-board .card .name { font-size: 0.9375rem; }
  /* Side by side, so that the description comes sooner */
  .task-board aside { gap: 0.875rem; }
  .task-board aside dl { display: flex; flex-wrap: wrap; gap: 0.375rem 1rem; font-size: 0.8125rem; }
  .task-board aside dl > div { display: flex; gap: 0.375rem; min-width: 0; }
  .task-board aside dl > .unset { display: none; }
}

/* Markdown */
.task-board .written { display: grid; grid-template-columns: minmax(0, 1fr); gap: 0.75rem; max-width: 46rem; font-size: 0.9375rem; line-height: 1.6; overflow-wrap: anywhere; }
.task-board .written :is(h3, h4, h5, h6) { margin-top: 0.5rem; font-size: 1rem; line-height: 1.4; }
.task-board .written h3 { font-size: 1.125rem; }
.task-board .written > :first-child { margin-top: 0; }
.task-board .written :is(ul, ol) { display: grid; gap: 0.25rem; margin: 0; padding-left: 1.375rem; }
.task-board .written ul { list-style: disc; }
.task-board .written ol { list-style: decimal; }
.task-board .written li::marker { color: var(--muted); }
.task-board .written li.task { margin-left: -1.375rem; list-style: none; }
.task-board .written input { width: 1rem; height: 1rem; margin: 0 0.25rem 0 0; padding: 0; vertical-align: -0.125rem; accent-color: var(--done); }
.task-board .written code { padding: 0.125rem 0.3125rem; border-radius: 4px; background: var(--hover); font-size: 0.875em; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.task-board .written pre { margin: 0; padding: 0.75rem 1rem; overflow-x: auto; border: 1px solid var(--line); border-radius: 8px; background: var(--ground); line-height: 1.5; }
.task-board .written pre code { padding: 0; background: none; overflow-wrap: normal; white-space: pre; }
.task-board .written blockquote { display: grid; gap: 0.5rem; margin: 0; padding-left: 1rem; border-left: 2px solid var(--edge); color: var(--muted); }
.task-board .written hr { width: 100%; margin: 0.25rem 0; border: 0; border-top: 1px solid var(--line); }
.task-board .written a:has(img) { justify-self: start; display: inline-block; }
.task-board .written img { display: block; max-width: 100%; max-height: 26rem; border: 1px solid var(--line); border-radius: 8px; }
/* Notion's own blocks */
.task-board .written .nested { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; gap: 0.75rem; }
.task-board .written :is(li, .nested) > :is(ul, ol) { margin-block: 0.25rem; }
.task-board .written .callout { display: flex; gap: 0.75rem; padding: 0.75rem 1rem; border-radius: 8px; background: var(--hover); }
.task-board .written .callout > .nested { flex: 1; }
.task-board .mine .written code, .task-board .written .callout code { background: var(--ground); }
.task-board .written .todo { display: flex; gap: 0.25rem; }
.task-board .written .todo input { flex: none; margin-top: 0.25rem; }
.task-board .written summary { width: fit-content; color: var(--strong); font-weight: 500; cursor: pointer; }
.task-board .written summary::marker { color: var(--muted); }
.task-board .written details > .nested { margin-top: 0.5rem; padding-left: 1.125rem; }
.task-board .written .side-by-side { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(12rem, 100%), 1fr)); gap: 0.75rem 1.5rem; }
.task-board .wide { overflow-x: auto; }
.task-board .written table { border-collapse: collapse; font-size: 0.875rem; }
.task-board .written :is(th, td) { padding: 0.375rem 1rem 0.375rem 0; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; overflow-wrap: normal; }
.task-board .written th { color: var(--strong); font-weight: 600; }
@media (prefers-reduced-motion: no-preference) {
  .task-board dialog[open] { animation: task-board-open 0.16s ease-out; }
  @keyframes task-board-open { from { opacity: 0; transform: translateY(0.5rem) scale(0.99); } }
}
`;

// src/index.js
var HOME = "/extensions/task-board/board";
var address = (id) => id ? `${HOME}/${id}` : HOME;
function activate(host) {
  if (host.apiVersion !== "1") throw new Error("task-board needs host API 1");
  const memory = newMemory();
  return host.registerPage("board", ({ container, path, navigate }) => {
    const styles = element("style", { textContent: styles_default });
    document.head.append(styles);
    const task = path.replaceAll("/", "") || null;
    const close = openPage({ container, task, memory, ask, address, navigate });
    return () => {
      close();
      styles.remove();
    };
  });
}
export {
  styles_default as STYLES,
  activate,
  newMemory,
  openPage
};
