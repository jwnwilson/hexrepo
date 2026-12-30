// Archived tasks stay in Notion, but leave the board, and agents don't take them.

import { closeDialog, openDialog } from "./dialog.js";
import { button, drawGlyph, drawTrouble, element, iconButton, pageLink, quiet, toneOf } from "./dom.js";
import { ask } from "./server.js";

const NOTICE_MS = 10_000;
const EXPLANATION = "These stay in Notion, but agents don't take them. Restoring one puts it back in its column.";

export const setArchived = (id, isArchived) => ask({ do: "archive", id, isArchived });

/** Says what was archived, with a way back. Lasts through a change of page. */
export function drawNotice(root, memory, undo) {
  const node = element("div", { className: "notice", attributes: { role: "status" } });
  root.append(node);
  let timer = null;
  const draw = () => {
    clearTimeout(timer);
    const { notice } = memory;
    const left = notice ? notice.until - Date.now() : 0;
    node.replaceChildren();
    if (left <= 0) return;
    node.append(
      element("span", {}, "Archived ", element("strong", { textContent: notice.title })),
      button("Undo", () => {
        memory.notice = null;
        draw();
        undo(notice);
      }),
    );
    timer = setTimeout(draw, left);
  };
  draw();
  return {
    show({ id, title }) {
      memory.notice = { id, title, until: Date.now() + NOTICE_MS };
      draw();
    },
    clear(id) {
      if (memory.notice?.id !== id) return;
      memory.notice = null;
      draw();
    },
    stop: () => clearTimeout(timer),
  };
}

export async function openArchive(root, { href, navigate, restored }) {
  const leave = () => closeDialog(dialog);
  const trouble = element("div");
  const list = element("ul", { className: "archive" }, quiet("Loading archived tasks…"));
  const heading = element("header", {}, element("h2", { textContent: "Archived tasks" }), iconButton("Close", "close", leave));
  const body = element("div", { className: "archive-body" }, element("p", { className: "quiet", textContent: EXPLANATION }), trouble, list);
  const dialog = openDialog(root, "Archived tasks", "small", leave, heading, body);

  const drawRow = (card) => {
    const restore = button("Restore", async () => {
      restore.disabled = true;
      const answer = await setArchived(card.id, false);
      restore.disabled = false;
      trouble.replaceChildren(...drawTrouble("ok" in answer ? null : answer));
      if (!("ok" in answer)) return;
      const next = row.nextElementSibling ?? row.previousElementSibling;
      row.remove();
      if (list.children.length === 0) list.append(quiet("No archived tasks."));
      (next?.querySelector("button") ?? dialog).focus();
      restored(card.id);
    });
    restore.setAttribute("aria-label", `Restore ${card.title}`);
    const glyph = drawGlyph(toneOf(card.status));
    const words = element("div", {}, pageLink(href(card.id), navigate, { textContent: card.title }), quiet(card.status));
    const row = element("li", {}, glyph, words, restore);
    return row;
  };

  const answer = await ask({ do: "archived" });
  if (!("ok" in answer)) {
    list.replaceChildren();
    trouble.replaceChildren(...drawTrouble(answer));
    return;
  }
  const { cards } = answer.ok;
  list.replaceChildren(...(cards.length > 0 ? cards.map(drawRow) : [quiet("No archived tasks.")]));
}
