// Approving the task's pull request.

import { changesOf } from "./drafts.js";
import { button, element } from "./dom.js";

export function approveOf({ kept, send }) {
  let task = null;
  const hint = element("p");
  // What is on the screen, so that nothing newer gets approved
  const post = () => {
    const after = task.messages.at(-1)?.id ?? null;
    send({ do: "approve", version: task.version, after }, (draft) => draft);
  };
  const approve = button("Approve", post, "primary");
  const bar = element("div", { className: "bar approve" }, hint, approve);

  return {
    bar,
    draw(next) {
      task = next;
      // An older server doesn't have it
      const { isOpen, hint: words } = task.approve ?? { isOpen: false, hint: "" };
      bar.hidden = words === "" || changesOf(kept.draft, task) !== null;
      hint.textContent = words;
      approve.hidden = !isOpen;
      approve.disabled = !isOpen || kept.isBusy;
    },
  };
}
