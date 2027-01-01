// Tasks that won't be done stay off the board, unless the owner wants to see them.

import { button } from "./dom.js";
import { remember, remembered } from "./stored.js";

const KEY = "task-board.show-closed"; // In this browser, so that it lasts

/** `refresh` asks the server again, which leaves the column out unless told. */
export function closedSwitch(refresh) {
  let isShown = remembered(KEY) !== null;
  const name = () => (isShown ? "Hide closed" : "Show closed");
  const node = button(name(), () => {
    isShown = !isShown;
    remember(KEY, isShown ? "yes" : null);
    node.textContent = name();
    refresh();
  });
  return { node, isShown: () => isShown };
}
