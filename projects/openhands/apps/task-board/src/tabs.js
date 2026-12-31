// On a small screen the board shows one column at a time. These tabs choose which, and
// say how many tasks each has. On a wide screen the styles hide them.

import { drawGlyph, drawer, element, toneOf } from "./dom.js";

/** The first to show: what needs the owner, or else the first column with tasks. */
function firstOf(columns) {
  const withCards = columns.filter(({ cards }) => cards.length > 0);
  return (withCards.find(({ title }) => toneOf(title) === "yours") ?? withCards[0] ?? columns[0])?.title;
}

/** `choose` is told which column was tapped, and `receive` makes a tab accept cards. */
export function columnTabs(memory, choose, receive) {
  const node = element("nav", { className: "tabs", attributes: { "aria-label": "Columns" } });
  const drawTab = (column, isShown) => {
    const { title, cards } = column;
    const count = element("span", { className: "count" }, drawGlyph(toneOf(title)), String(cards.length));
    const name = element("span", { textContent: title });
    const tab = element("button", { type: "button", attributes: { "aria-pressed": String(isShown) } }, name, " ", count);
    tab.dataset.tone = toneOf(title);
    tab.addEventListener("click", () => {
      memory.column = title;
      choose();
    });
    receive(tab, column);
    return tab;
  };
  // Not in the memory, or the board would open there again although something else needs the owner
  let first = null;
  let isSettled = false;
  const drawTabs = drawer(node, (columns, shown) => columns.map((column) => drawTab(column, column.title === shown)));

  return {
    node,
    /**
     * Returns the title of the column to show. While the board is open, it only changes when
     * the owner chooses another, or when the first fresh list replaces an old one.
     */
    draw(columns, isFresh) {
      const has = (name) => columns.some(({ title }) => title === name);
      if (!isSettled || !has(first)) first = firstOf(columns);
      isSettled ||= isFresh;
      const shown = has(memory.column) ? memory.column : first;
      const focused = [...node.children].indexOf(document.activeElement);
      drawTabs(columns, shown);
      node.children[focused]?.focus();
      return shown;
    },
  };
}
