// Which Notion view the board shows, and changing it.

import { closeDialog, openDialog } from "./dialog.js";
import { button, drawTrouble, element, iconButton, labelled } from "./dom.js";

const EXPLANATION =
  "The board shows the tasks in this view, and agents on this server only take tasks from it. If another tool also takes tasks, its view must not share any with this one. In Notion, open the view and copy its address.";

/** `save` resolves to what the server answered. */
export function changeView(root, view, save) {
  const leave = () => closeDialog(dialog);
  const link = element("input", { type: "url", value: view?.url ?? "", placeholder: "https://www.notion.so/…?v=…" });
  const trouble = element("div");
  const use = button("Use this view", () => {}, "primary");
  use.type = "submit";
  const form = element(
    "form",
    { noValidate: true },
    element("p", { textContent: EXPLANATION }),
    labelled("Link to a Notion view", link),
    trouble,
    element("div", { className: "actions" }, button("Cancel", leave), use),
  );
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    use.disabled = true;
    const answer = await save(link.value.trim());
    use.disabled = false;
    if ("ok" in answer) leave();
    else trouble.replaceChildren(...drawTrouble(answer));
  });
  const heading = element("header", {}, element("h2", { textContent: "Change the Notion view" }), iconButton("Close", "close", leave));
  const dialog = openDialog(root, "Change the Notion view", "small", leave, heading, form);
  link.select();
}
