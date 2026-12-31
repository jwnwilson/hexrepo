// Which Notion view the board shows, and changing it.

import { askForLink } from "./link.js";

const WORDS = {
  title: "Change the Notion view",
  explanation:
    "The board shows the tasks in this view, and agents on this server only take tasks from it. If another tool also takes tasks, its view must not share any with this one. In Notion, open the view and copy its address.",
  label: "Link to a Notion view",
  placeholder: "https://www.notion.so/…?v=…",
  action: "Use this view",
};

/** `save` resolves to what the server answered. */
export const changeView = (root, view, save) => askForLink(root, { ...WORDS, value: view?.url }, save);
