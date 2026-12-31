// The board's page, for any app that shows it: OpenHands (index.js) and Pi Roam.

import { openBoard } from "./board.js";
import { element } from "./dom.js";
import { openTask } from "./task.js";

/** What the page keeps while the owner moves around: what was typed, and the last list. Give each page the same one. */
export const newMemory = () => ({ tasks: new Map(), list: null, column: null, isWide: false, notice: null, lastTask: null, open: null });

/**
 * Shows the board in `container`, and `task` over it unless that is null. Returns how to close it.
 *
 * `app` is what differs between apps:
 * - `ask(request)` resolves to what board.py answers, or to {error, message}. It never throws.
 * - `address(id)` is the address of a task, or of the board for null.
 * - `navigate(address)` goes there, and opens the page again.
 */
export function openPage({ container, task, memory, ...app }) {
  const page = { task };
  memory.open = page;
  const root = element("div", { className: "task-board" });
  container.append(root);
  const board = openBoard(root, memory, app);
  const stopTask = task ? openTask(root, task, memory, app, board) : null;
  // Back where the owner was
  if (!task && memory.lastTask) board.focusCard(memory.lastTask);
  memory.lastTask = task;
  return () => {
    if (memory.open === page) memory.open = null;
    stopTask?.();
    board.stop();
    root.remove();
  };
}
