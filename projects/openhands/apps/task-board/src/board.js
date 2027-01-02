import { drawNotice, openArchive, setArchived } from "./archive.js";
import { closedSwitch } from "./closed.js";
import { button, drawGlyph, drawTrouble, drawer, element, newTab, pageLink, quiet, toneOf, troubleNow, unlessSignedOut, drawIcon, iconButton } from "./dom.js";
import { projectBar } from "./projects.js";
import { openPulls } from "./pulls.js";
import { keepFresh, problem } from "./server.js";
import { columnTabs } from "./tabs.js";
import { changeView } from "./view.js";

const UNSAVED = "This task has unsaved changes. Open it and save them first.";
const YOURS = "yours";

export function openBoard(root, memory, app) {
  const { ask, address, navigate } = app;
  let dragged = null;
  let moving = null;
  let refusal = null;

  const state = element("p", { className: "quiet" });
  const source = element("div", { className: "source" });
  // The column may be out of sight on a medium screen. A small one has tabs
  const jump = button("", () => {
    columns.querySelector(`.${YOURS}`)?.scrollIntoView({ block: "nearest", inline: "start", behavior: "smooth" });
  }, "jump");
  const trouble = element("div");
  const showTrouble = drawer(trouble, drawTrouble);
  const columns = element("div", { className: "columns" });
  jump.hidden = true;

  const saveAnd = async (request) => {
    const answer = await fresh.change(() => ask(request));
    if ("ok" in answer) await fresh.refresh();
    return answer;
  };
  const saveView = (link) => saveAnd({ do: "view", link });
  const projects = projectBar(
    root,
    () => fresh.draw(),
    (name) => saveAnd({ do: "project", name }),
  );
  const drawSource = drawer(source, (view) => {
    const name = view && `Notion view: ${view.name}`;
    return [
      ...(view ? [view.url ? newTab(view.url, name, drawIcon("outside")) : quiet(name)] : []),
      button("Change", () => changeView(root, view, saveView)),
    ];
  });
  const restored = (id) => {
    notice.clear(id);
    return fresh.refresh();
  };
  // Counts as a change, so that an answer from before the click is thrown away
  const closed = closedSwitch(async () => {
    await fresh.change(async () => {});
    await fresh.refresh();
  });
  const archived = button("Archived", () =>
    openArchive(root, app, restored),
  );
  const pulls = button("Pull requests", () => openPulls(root, app));

  // It is gone at once, even if the refresh is slow or fails
  const leave = (card) => {
    notice.show(card);
    // With a direct link, the board may not have loaded yet
    fresh.update((list) => list && { ...list, columns: without(list.columns, card.id) });
  };
  const archive = async (card) => {
    refusal = null;
    const answer = await fresh.change(() => setArchived(ask, card.id, true));
    if ("ok" in answer) {
      leave(card);
    } else {
      refusal = answer;
      fresh.draw();
    }
    await fresh.refresh();
  };
  const undo = async ({ id }) => {
    const answer = await fresh.change(() => setArchived(ask, id, false));
    refusal = "ok" in answer ? null : answer;
    await fresh.refresh();
  };

  const tools = element("div", { className: "tools" }, source, closed.node, archived, pulls);
  const heading = element("h1", { textContent: "Agent tasks" });
  root.append(element("header", { className: "top" }, heading, state, jump, tools), projects.node, trouble);
  const notice = drawNotice(root, memory, undo);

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

  const isUnsaved = (id) => Boolean(memory.tasks.get(id)?.draft.base);
  const accepts = ({ drop }) => dragged !== null && moving === null && drop !== null && drop !== dragged.status;
  const drag = (card) => {
    dragged = card;
    for (const each of [...columns.children, ...tabs.node.children]) each.toggleAttribute("data-accepts", accepts(each.column));
    if (!card) fresh.draw();
  };
  const drop = (column) => {
    const card = dragged;
    // Or To Do would start an agent on the old text
    const isKept = isUnsaved(card.id);
    if (isKept) refusal = problem("unsaved", UNSAVED);
    drag(null);
    if (!isKept) move(card, column);
  };
  /** Lets cards be dropped on a column, or on its tab. */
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
  const drawColumns = drawer(columns, (list, shown, unsaved) =>
    list.map((column) => {
      const node = drawColumn(column, { unsaved, address, navigate, drag, archive });
      node.toggleAttribute("data-shown", column.title === shown);
      receive(node, column);
      return node;
    }),
  );
  const choose = () => {
    fresh.draw();
    // Or a long column would leave the next one scrolled halfway
    const isScrolled = columns.getBoundingClientRect().top < tabs.node.getBoundingClientRect().bottom;
    if (!isScrolled) return;
    columns.style.scrollMarginTop = `${tabs.node.offsetHeight + 4}px`; // The tabs stay on top of it
    columns.scrollIntoView({ block: "start" });
  };
  const tabs = columnTabs(memory, choose, receive);
  root.append(tabs.node, columns);

  const fresh = keepFresh(
    () => ask({ do: "list", closed: closed.isShown() }),
    ({ value: list, at, trouble: now }) => {
      memory.list = list;
      showTrouble(...troubleNow(refusal, now, at));
      if (!list) {
        // Choosing another view may be what makes the board work again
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
      // Drawing now would take away the card that is being dragged
      if (dragged) return;
      const focused = document.activeElement?.dataset.card;
      const unsaved = list.columns.flatMap(({ cards }) => cards.map(({ id }) => id)).filter(isUnsaved);
      const drawn = columnsNow(inProject, moving);
      drawColumns(drawn, tabs.draw(drawn, at !== null), unsaved);
      if (focused) focusCard(focused);
    },
    () => {
      refusal = unlessSignedOut(refusal);
    },
    memory.list,
  );
  const focusCard = (id) => {
    const card = [...columns.querySelectorAll("a")].find(({ dataset }) => dataset.card === id);
    card?.focus();
    // On a small screen it may be in a column that isn't shown, where nothing can have the keyboard
    if (card && document.activeElement !== card) tabs.node.querySelector('[aria-pressed="true"]')?.focus();
  };
  fresh.draw();
  const stop = () => {
    fresh.stop();
    notice.stop();
  };
  return { stop, refresh: fresh.refresh, focusCard, archived: leave, restored };
}

const isEmpty = (columns) => columns.every(({ cards }) => cards.length === 0);

function stateOf({ notice, columns }, inProject) {
  if (isEmpty(columns)) return `${notice} No tasks yet. Add one in Notion.`.trim();
  if (isEmpty(inProject)) return `${notice} No tasks in this project.`.trim();
  return notice || "Agents are taking tasks";
}

const without = (columns, id) =>
  columns.map((column) => ({ ...column, cards: column.cards.filter((card) => card.id !== id) }));

/** With a moving card where it was dropped, until the server has answered. */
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

function drawCard(card, { unsaved, address, navigate, drag, archive }) {
  const isUnsaved = unsaved.includes(card.id);
  const properties = { className: "card", draggable: true, dataset: { card: card.id } };
  const details = [
    ...(card.taskId ? [element("span", { className: "task-id", textContent: card.taskId })] : []),
    ...(card.note ? [element("span", { className: "note", textContent: card.note })] : []),
    ...(isUnsaved ? [element("span", { className: "note", textContent: "Unsaved changes" })] : []),
    ...(card.tags ?? []).map((tag) => element("span", { className: "tag", textContent: tag })),
  ];
  const parts = [
    element("span", { className: "name", textContent: card.title }),
    ...(details.length > 0 ? [element("span", { className: "details" }, ...details)] : []),
  ];
  const link = pageLink(address(card.id), navigate, properties, ...parts);
  link.addEventListener("dragstart", (event) => {
    event.dataTransfer?.setData("text/plain", card.title); // Firefox needs some
    drag(card);
  });
  link.addEventListener("dragend", () => drag(null));
  const node = element("div", { className: "slot" }, link);
  // What was typed would be out of sight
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
