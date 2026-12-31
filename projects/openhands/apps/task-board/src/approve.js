// Approving the task's pull request.

import { changesOf } from "./drafts.js";
import { button, element } from "./dom.js";

const CHANGED = "The code changed while this task was open. Look at the pull request again.";

export function approveOf({ kept, send }) {
  let task = null;
  // The first commit on the screen. The task refreshes by itself, and the button must
  // not move to newer code without the reader noticing
  let seen = null;
  const hint = element("p");
  const approve = button("Approve", () => send({ do: "approve", commit: seen }, (draft) => draft), "primary");
  const look = button("I looked again", () => {
    seen = task.approve.commit;
    draw(task);
  });
  const bar = element("div", { className: "bar approve" }, hint, look, approve);

  function draw(now) {
    task = now;
    // An older server doesn't have it, or names no commit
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

  return { bar, draw };
}
