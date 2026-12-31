// One task, in a window over the board.

import { openDialog } from "./dialog.js";
import { EMPTY, changesOf, isOutdated, isSaved, withoutEdit } from "./drafts.js";
import { button, drawIcon, drawTrouble, drawer, element, iconButton, newTab, rename, troubleNow, unlessSignedOut } from "./dom.js";
import { messagesOf, replyOf } from "./messages.js";
import { keepFresh } from "./server.js";
import { statusMenu } from "./status.js";
import { wordsOf } from "./words.js";

export function openTask(root, id, memory, { ask, address, navigate }, board) {
  const leave = () => navigate(address(null));
  // One for each task, also while a reply is on its way and another page is open
  const kept = memory.tasks.get(id) ?? { draft: EMPTY, isEditing: false, isBusy: false, refusal: null, redraw() {} };
  memory.tasks.set(id, kept);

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
    if ("ok" in answer) board.refresh();
    return answer;
  };

  const archive = async (task, isArchived) => {
    const answer = await run({ do: "archive", isArchived });
    if ("ok" in answer && isArchived) {
      board.archived(task);
      // Unless the owner went somewhere else before the answer came
      if (memory.open && [id, null].includes(memory.open.task)) leave();
      return;
    }
    kept.redraw();
    const refreshBoard = "ok" in answer ? board.restored(id) : board.refresh();
    await Promise.all([fresh.refresh(), refreshBoard]);
  };

  const page = drawWindow({ root, kept, memory, setDraft, send, archive, leave });
  const fresh = keepFresh(
    () => ask({ do: "read", id }),
    page.draw,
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
    page.stop();
    // The next page sets its own
    kept.redraw = () => {};
  };
}

function drawWindow({ root, kept, memory, setDraft, send, archive, leave }) {
  let task = null;
  const status = statusMenu((name) => send({ do: "save", version: task.version, status: name }, (draft) => draft));
  const trouble = element("div");
  const showTrouble = drawer(trouble, drawTrouble);
  const waiting = element("p", { className: "waiting" });
  const tools = { kept, setDraft, send };
  const [words, messages, reply] = [wordsOf(tools), messagesOf(), replyOf(tools)];
  const facts = element("aside", { attributes: { "aria-label": "Details" } });
  const drawFacts = drawer(facts, factsOf);
  const main = element("div", { className: "main" }, ...words.nodes, ...messages.nodes);
  const body = element("div", { className: "body" }, element("div", { className: "heading-row" }, ...words.heading), facts, main);
  const foot = element("footer", {}, words.bar, reply.bar);

  const size = iconButton("", "expand", () => {
    memory.isWide = !memory.isWide;
    setSize();
  });
  const put = iconButton("Archive", "archive", () => archive(task, true));
  const banner = element(
    "div",
    { className: "banner" },
    element("p", { textContent: "This task is archived. Agents don't take it." }),
    button("Restore", () => archive(task, false)),
  );
  const head = element("header", {}, status.node, element("span", { className: "space" }), put, size, iconButton("Close", "close", leave));
  const dialog = openDialog(root, "Task", "task", leave, head, banner, trouble, waiting, body, foot);
  const setSize = () => {
    dialog.toggleAttribute("data-wide", memory.isWide);
    rename(size, memory.isWide ? "Exit full screen" : "Full screen");
    size.replaceChildren(drawIcon(memory.isWide ? "shrink" : "expand"));
    // The fields wrap differently now
    if (task) for (const part of [words, reply]) part.draw(task);
  };
  setSize();

  const draw = ({ value, at, trouble: now }) => {
    task = value;
    showTrouble(...troubleNow(kept.refusal, now, at));
    for (const part of [status.node, body, foot]) part.hidden = !task;
    banner.hidden = !task?.isArchived;
    put.hidden = !task || task.isArchived;
    if (!task) {
      const typed = [kept.draft.title, kept.draft.text, kept.draft.reply].filter(Boolean);
      // So that nothing typed is lost with a deleted task
      waiting.textContent = now ? typed.join("\n\n") : "Loading the task…";
      return;
    }
    waiting.textContent = "";
    dialog.setAttribute("aria-label", task.title);
    const isUnsaved = changesOf(kept.draft, task) !== null;
    put.disabled = kept.isBusy || isUnsaved || !task.canArchive;
    rename(put, task.archiveHint || "Archive");
    // Moving it to To Do first would start an agent on the old text
    status.draw(task, kept.isBusy || isUnsaved || task.isArchived);
    for (const part of [words, messages, reply]) part.draw(task);
    drawFacts(task.attributes ?? [], task.pullRequest, task.conversation, task.notionUrl);
  };
  return { draw, stop: status.stop };
}

/** The task's other columns in Notion. They are changed there. */
function factsOf(attributes, pullRequest, conversation, notionUrl) {
  const links = [
    [pullRequest, "Pull request"],
    [conversation, "Conversation"],
    [notionUrl, "Open in Notion"],
  ].filter(([href]) => href);
  return [
    ...(links.length > 0
      ? [element("div", { className: "links" }, ...links.map(([href, name]) => newTab(href, name, drawIcon("outside"))))]
      : []),
    element("dl", {}, ...attributes.map(({ name, values }) =>
      element("div", { className: values.length === 0 ? "unset" : "" }, element("dt", { textContent: name }), drawValues(values)),
    )),
  ];
}

function drawValues(values) {
  if (values.length === 0) return element("dd", { className: "quiet", textContent: "Empty" });
  const drawn = values.map(({ text, link, isTag }) => {
    if (link) return newTab(link, text);
    return element("span", { className: isTag ? "tag" : "", textContent: text });
  });
  return element("dd", {}, ...drawn);
}
