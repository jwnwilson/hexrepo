// The task board's page inside OpenHands. It draws what /board-api/ answers. Columns,
// labels, hints and errors about tasks are decided there, in src/harness_helper/domain/task_board.py.

import { element } from "./dom.js";
import { newMemory, openPage } from "./page.js";
import { ask } from "./server.js";
import STYLES from "./styles.css";

export { newMemory, openPage, STYLES }; // For Pi Roam, which shows the same page

const HOME = "/extensions/task-board/board";
const address = (id) => (id ? `${HOME}/${id}` : HOME);

export function activate(host) {
  if (host.apiVersion !== "1") throw new Error("task-board needs host API 1");
  const memory = newMemory();
  return host.registerPage("board", ({ container, path, navigate }) => {
    const styles = element("style", { textContent: STYLES });
    document.head.append(styles);
    const task = path.replaceAll("/", "") || null;
    const close = openPage({ container, task, memory, ask, address, navigate });
    return () => {
      close();
      styles.remove();
    };
  });
}
