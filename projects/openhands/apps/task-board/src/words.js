// A task's title and description, and changing them.

import { changesOf, excess, isOutdated, withoutEdit } from "./drafts.js";
import { button, drawer, element, fit, labelled, quiet, setValue } from "./dom.js";
import { drawMarkdown } from "./markdown.js";

const MAX_TITLE = 200; // As in board.py
const IS_IMAGE_LINK = /^https:\/\/\S+$/;

export function wordsOf({ kept, setDraft, send }) {
  let task = null;
  const title = element("textarea", { className: "title", rows: 1, attributes: { "aria-label": "Title" } });
  const titleHint = element("p", { className: "quiet" });
  const conflict = element("div");
  const type = (typed) => {
    const now = { title: task.title, text: task.text };
    // What the owner started from. A new start if nothing was changed yet
    const base = changesOf(kept.draft, task) ? (kept.draft.base ?? now) : now;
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
    // The service may only have moved the task on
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
  const drawConflict = drawer(conflict, (newer) => (newer ? [drawClash(newer, kept, setDraft)] : []));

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
    },
  };
}

/** Without the keys of files that Notion stores, which are new in each answer. */
const withoutKeys = (text) => text.replace(/\?[^\s)>]*X-Amz-[^\s)>]*/g, "");

/** Reads like a document. A click on Edit shows the markdown. */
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
    const { selectionEnd: at, value } = field;
    const [before, after] = [value.slice(0, at).trimEnd(), value.slice(at).trimStart()];
    type({ text: [before, markdown, after].filter(Boolean).join("\n\n") });
    field.focus();
  };
  const form = imageForm(insert);
  field.addEventListener("input", () => {
    fit(field);
    type({ text: field.value });
  });
  const drawRead = drawer(read, (text) =>
    text ? [drawMarkdown(text)] : [quiet("No description yet.")],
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
      // Or every refresh would load the same pictures again
      if (withoutKeys(text) !== withoutKeys(shown)) shown = text;
      drawRead(shown);
    },
  };
}

function imageForm(insert) {
  const link = element("input", { type: "url", placeholder: "https://…" });
  const name = element("input", { type: "text", placeholder: "The menu, half open" });
  const hint = element("p", { className: "quiet", attributes: { role: "status" } });
  const add = button("Add", () => {}, "primary");
  add.type = "submit";
  const form = element("form", { className: "image-form", noValidate: true, hidden: true }, labelled("Link to the image", link), labelled("What it shows", name), add, hint);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const address = link.value.trim();
    hint.textContent = IS_IMAGE_LINK.test(address) ? "" : "The link must start with https:// and have no spaces.";
    if (hint.textContent) return;
    insert(`![${name.value.trim().replace(/[[\]]/g, "") || "Image"}](<${address}>)`);
    link.value = "";
    name.value = "";
    form.hidden = true;
  });
  return form;
}

function drawClash(newer, kept, setDraft) {
  // It now holds a file that Notion stores, so the server would refuse ours
  const isLocked = newer.text === null && kept.draft.text !== undefined;
  const choice = (name, draft) => button(name, () => setDraft(draft(kept.draft)));
  return element(
    "section",
    { className: "clash", attributes: { "aria-label": "The new version" } },
    element("p", {
      attributes: { role: "alert" },
      textContent: "This task changed in Notion while you were editing. Your text is still here.",
    }),
    quiet("The new version:"),
    element("strong", { textContent: newer.title }),
    drawMarkdown(newer.text ?? newer.readOnlyText ?? ""),
    ...(isLocked ? [quiet("The new text can only be edited in Notion. Copy yours if you still need it.")] : []),
    element(
      "div",
      { className: "actions" },
      ...(isLocked ? [] : [choice("Use mine", ({ ...draft }) => ({ ...draft, base: { title: newer.title, text: newer.text } }))]),
      choice("Use the new one", (draft) => {
        kept.isEditing = false;
        return withoutEdit(draft);
      }),
    ),
  );
}
