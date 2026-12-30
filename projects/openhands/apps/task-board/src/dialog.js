// A window over the board. The browser keeps the keyboard inside it.

import { element } from "./dom.js";

/** `close` is told when the owner asks to leave, with Esc or a click beside it. */
export function openDialog(root, name, className, close, ...children) {
  const dialog = element("dialog", { className, tabIndex: -1, attributes: { "aria-label": name } }, ...children);
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });
  // Both, or selecting text and letting go outside would close it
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

/** Closes it first, so that the browser puts the keyboard back where it was. */
export function closeDialog(dialog) {
  dialog.close();
  dialog.remove();
}
