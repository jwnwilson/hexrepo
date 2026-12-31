// Which project's tasks the board shows, and where tasks without one go. Only for a tool that has projects.

import { askFor } from "./ask.js";
import { button, drawer, element, labelled, quiet } from "./dom.js";

const KEY = "task-board.project"; // In this browser, so that it lasts
const ALL = ""; // No project has this name
const WORDS = {
  title: "Change the default project",
  explanation:
    "Tasks without a project in Notion start in this one. If Pi Roam has no project with this name, it is created with the next task. Sessions that exist already stay where they are.",
  label: "Name of the project",
  action: "Save",
  type: "text",
};

const isSame = (one, other) => one.toLowerCase() === other.toLowerCase();

/** A browser can refuse to store anything. Then the choice lasts until the page is left. */
function remembered() {
  try {
    return document.defaultView.localStorage.getItem(KEY) ?? ALL;
  } catch {
    return ALL;
  }
}

function remember(name) {
  try {
    document.defaultView.localStorage.setItem(KEY, name);
  } catch {
    // It still filters
  }
}

/** `choose` is told that another project was picked. `save` resolves to what the server answered about a new default. */
export function projectBar(root, choose, save) {
  let projects = null;
  let picked = remembered();
  const filter = element("select");
  filter.addEventListener("change", () => {
    picked = filter.value;
    remember(picked);
    choose();
  });
  const current = element("span");
  const change = button("Change", () => askFor(root, { ...WORDS, value: projects.default }, save));
  change.setAttribute("aria-label", "Change default project");
  const field = labelled("Project", filter);
  const node = element("div", { className: "projects", hidden: true }, field, element("div", {}, current, change));

  const drawOptions = drawer(filter, (names) =>
    [["All projects", ALL], ...names.map((name) => [name, name])].map(([textContent, value]) =>
      element("option", { textContent, value }),
    ),
  );
  const drawDefault = drawer(current, (name) => [quiet("Default project: "), name]);

  return {
    node,
    draw(next) {
      projects = next;
      node.hidden = !projects;
      if (!projects) return;
      // The server may spell it differently now, or have no task of it any more
      const spelled = projects.names.find((name) => isSame(name, picked));
      const isMissing = picked !== ALL && spelled === undefined;
      drawOptions(isMissing ? [...projects.names, picked] : projects.names);
      filter.value = spelled ?? picked;
      drawDefault(projects.default);
    },
    isFiltering: () => projects !== null && picked !== ALL,
    /** The columns with only the picked project's cards. */
    filtered(columns) {
      if (!this.isFiltering()) return columns;
      return columns.map((column) => ({ ...column, cards: column.cards.filter(({ project }) => isSame(project, picked)) }));
    },
  };
}
