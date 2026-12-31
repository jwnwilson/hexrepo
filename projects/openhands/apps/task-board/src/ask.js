// A small window that asks for one thing, such as a link.

import { closeDialog, openDialog } from "./dialog.js";
import { button, drawTrouble, element, iconButton, labelled } from "./dom.js";

/** `save` resolves to what the server answered. */
export function askFor(root, { title, explanation, label, placeholder = "", action, value, type = "url" }, save) {
  const leave = () => closeDialog(dialog);
  const field = element("input", { type, value: value ?? "", placeholder });
  const trouble = element("div");
  const use = button(action, () => {}, "primary");
  use.type = "submit";
  const form = element(
    "form",
    { noValidate: true },
    element("p", { textContent: explanation }),
    labelled(label, field),
    trouble,
    element("div", { className: "actions" }, button("Cancel", leave), use),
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
