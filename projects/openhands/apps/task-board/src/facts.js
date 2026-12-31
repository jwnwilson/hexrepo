// What else is known about a task: its links and its other columns in Notion.

import { button, drawIcon, drawer, element, newTab } from "./dom.js";
import { askForLink } from "./link.js";

const WORDS = {
  explanation:
    "Approving this task approves this pull request, which is then merged. Agents also continue on it. It must be in the repository they work in. To remove it, clear the link.",
  label: "Link to a pull request",
  placeholder: "https://github.com/…/pull/…",
  action: "Save link",
};

/** `saveLink` resolves to what the server answered. */
export function factsOf(root, saveLink) {
  let link = null;
  const links = element("div", { className: "links" });
  const columns = element("dl");
  const change = button("", () => askForLink(root, { ...WORDS, title: change.textContent, value: link }, saveLink), "change-link");
  const drawLinks = drawer(links, linksOf);
  const drawColumns = drawer(columns, columnsOf);
  const node = element("aside", { attributes: { "aria-label": "Details" } }, element("div", {}, links, change), columns);
  return {
    node,
    draw(task, isBusy) {
      link = task.pullRequest;
      drawLinks(task.pullRequest, task.conversation, task.notionUrl);
      drawColumns(task.attributes ?? []);
      change.textContent = link ? "Change pull request" : "Add a pull request";
      change.disabled = isBusy;
    },
  };
}

const linksOf = (pullRequest, conversation, notionUrl) =>
  [
    [pullRequest, "Pull request"],
    [conversation, "Conversation"],
    [notionUrl, "Open in Notion"],
  ]
    .filter(([href]) => href)
    .map(([href, name]) => newTab(href, name, drawIcon("outside")));

/** They are changed in Notion. */
const columnsOf = (attributes) =>
  attributes.map(({ name, values }) =>
    element("div", { className: values.length === 0 ? "unset" : "" }, element("dt", { textContent: name }), drawValues(values)),
  );

function drawValues(values) {
  if (values.length === 0) return element("dd", { className: "quiet", textContent: "Empty" });
  const drawn = values.map(({ text, link, isTag }) => {
    if (link) return newTab(link, text);
    return element("span", { className: isTag ? "tag" : "", textContent: text });
  });
  return element("dd", {}, ...drawn);
}
