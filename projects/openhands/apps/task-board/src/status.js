// The status of a task, as a menu.

import { drawGlyph, drawIcon, drawer, element, toneOf } from "./dom.js";

/**
 * `choose` gets the new status. The arrow keys only move through the menu, because
 * passing To Do on the way to Done must not start an agent.
 */
export function statusMenu(choose) {
  const now = element("button", { type: "button", className: "status", attributes: { "aria-haspopup": "menu", "aria-expanded": "false" } });
  const menu = element("div", { className: "menu", hidden: true, attributes: { role: "menu", "aria-label": "Change status" } });
  const node = element("div", { className: "status-menu" }, now, menu);
  const items = () => [...menu.children];

  const toggle = (isOpen, isBack = true) => {
    if (menu.hidden === !isOpen) return;
    menu.hidden = !isOpen;
    now.setAttribute("aria-expanded", String(isOpen));
    if (isOpen) (items().find((item) => item.ariaChecked === "true") ?? items()[0]).focus();
    else if (isBack) now.focus();
  };
  const outside = (event) => {
    if (!node.contains(event.target)) toggle(false, false);
  };
  now.addEventListener("click", () => toggle(menu.hidden));
  node.addEventListener("focusout", ({ relatedTarget }) => {
    if (relatedTarget && !node.contains(relatedTarget)) toggle(false, false);
  });
  node.addEventListener("keydown", (event) => {
    const at = items().indexOf(document.activeElement);
    const last = items().length - 1;
    const goal = { ArrowDown: at === last ? 0 : at + 1, ArrowUp: at <= 0 ? last : at - 1, Home: 0, End: last }[event.key];
    if (event.key === "Escape" && !menu.hidden) {
      event.preventDefault(); // Or the whole window would close
      toggle(false);
    } else if (goal !== undefined) {
      event.preventDefault();
      if (menu.hidden) toggle(true);
      else items()[goal].focus();
    }
  });
  document.addEventListener("pointerdown", outside);

  const drawNow = drawer(now, (status) => [drawGlyph(toneOf(status)), status || "No status", drawIcon("down")]);
  const drawItems = drawer(menu, (status, statuses, hints) =>
    statuses.map((name) => {
      const isNow = name === status;
      const attributes = { role: "menuitemradio", "aria-checked": String(isNow) };
      const words = element("span", {}, name, ...(hints[name] && !isNow ? [element("small", { textContent: hints[name] })] : []));
      const item = element("button", { type: "button", tabIndex: -1, attributes }, drawGlyph(toneOf(name)), words);
      item.ariaChecked = String(isNow);
      item.addEventListener("click", () => {
        toggle(false);
        if (!isNow) choose(name);
      });
      return item;
    }),
  );

  return {
    node,
    draw({ status, statuses, statusHints = {} }, isLocked) {
      drawNow(status);
      drawItems(status, statuses, statusHints);
      now.disabled = isLocked;
      if (isLocked) toggle(false, false);
    },
    stop: () => document.removeEventListener("pointerdown", outside),
  };
}
