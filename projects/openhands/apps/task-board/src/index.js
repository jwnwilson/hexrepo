// The task board's page inside OpenHands. It draws what /board-api/ answers. Columns,
// labels, hints and errors about tasks are decided there, in src/notion_station/board.py.

import { openBoard } from "./board.js";
import { element } from "./dom.js";
import STYLES from "./styles.css";
import { openTask } from "./task.js";

export function activate(host) {
  if (host.apiVersion !== "1") throw new Error("task-board needs host API 1");
  const memory = { tasks: new Map(), list: null, isWide: false, notice: null, lastTask: null };
  return host.registerPage("board", ({ container, path, navigate }) => {
    const styles = element("style", { textContent: STYLES });
    const root = element("div", { className: "task-board" });
    document.head.append(styles);
    container.append(root);
    const id = path.replaceAll("/", "");
    const board = openBoard(root, memory, navigate);
    const stopTask = id ? openTask(root, id, memory, navigate, board) : null;
    // Back where the owner was
    if (!id && memory.lastTask) board.focusCard(memory.lastTask);
    memory.lastTask = id || null;
    return () => {
      stopTask?.();
      board.stop();
      styles.remove();
      root.remove();
    };
  });
}
