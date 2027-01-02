// The open pull requests that no task is about, such as from a chat, to approve here.

import { closeDialog, openDialog } from "./dialog.js";
import { button, drawIcon, drawTrouble, element, iconButton, newTab, quiet } from "./dom.js";

const TITLE = "Pull requests";
const EXPLANATION = "These aren't about a task on the board. Look at one on GitHub first, then approve it here to merge it into main.";
const NONE = "No pull requests are open, apart from those of tasks.";

export async function openPulls(root, { ask }) {
  const leave = () => closeDialog(dialog);
  const trouble = element("div");
  const list = element("ul", { className: "archive" }, quiet("Loading pull requests…"));
  const heading = element("header", {}, element("h2", { textContent: TITLE }), iconButton("Close", "close", leave));
  const body = element("div", { className: "archive-body" }, element("p", { className: "quiet", textContent: EXPLANATION }), trouble, list);
  const dialog = openDialog(root, TITLE, "small", leave, heading, body);
  const showTrouble = (now) => trouble.replaceChildren(...drawTrouble(now));

  const drawRow = ({ number, title, url, approve: offer }) => {
    const words = element("div", {}, newTab(url, `#${number} ${title}`, drawIcon("outside")), quiet(offer.hint));
    const row = element("li", {}, words);
    if (!offer.isOpen) return row;
    const approve = button("Approve", async () => {
      approve.disabled = true;
      // The commit on the screen, so that newer code is refused
      const answer = await ask({ do: "approve-pull", number, commit: offer.commit });
      if ("ok" in answer) {
        showTrouble(null);
        row.replaceWith(drawRow(answer.ok.pull));
      } else {
        // Shows the newer commit, or the same one could only be refused again
        await load({ ...answer, message: `#${number}: ${answer.message}` });
      }
      dialog.focus();
    });
    approve.setAttribute("aria-label", `Approve #${number} ${title}`);
    row.append(approve);
    return row;
  };

  /** `refusal` is why the owner's last click didn't work. */
  const load = async (refusal = null) => {
    const answer = await ask({ do: "pulls" });
    showTrouble(refusal ?? ("ok" in answer ? null : answer));
    const pulls = answer.ok?.pulls ?? [];
    list.replaceChildren(...(pulls.length > 0 ? pulls.map(drawRow) : "ok" in answer ? [quiet(NONE)] : []));
  };
  await load();
}
