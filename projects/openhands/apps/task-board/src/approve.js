// Approving the task's pull request.

import { changesOf } from "./drafts.js";
import { button, element } from "./dom.js";

export function approveOf({ kept, send }) {
  let commit = null;
  const hint = element("p");
  // The commit on the screen, so that nothing newer gets approved
  const approve = button("Approve", () => send({ do: "approve", commit }, (draft) => draft), "primary");
  const bar = element("div", { className: "bar approve" }, hint, approve);

  return {
    bar,
    draw(task) {
      // An older server doesn't have it, or names no commit
      const offer = task.approve ?? { isOpen: false, hint: "" };
      const isOpen = offer.isOpen && Boolean(offer.commit);
      commit = offer.commit;
      bar.hidden = offer.hint === "" || changesOf(kept.draft, task) !== null;
      hint.textContent = offer.hint;
      approve.hidden = !isOpen;
      approve.disabled = !isOpen || kept.isBusy;
    },
  };
}
