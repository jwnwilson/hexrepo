// Small parts that every piece of the page uses.

import { SIGNED_OUT } from "./server.js";

/** Text goes in as text, never as HTML: it comes from Notion and from agents. */
export function element(tag, { dataset, attributes, ...properties } = {}, ...children) {
  const made = Object.assign(document.createElement(tag), properties);
  Object.assign(made.dataset, dataset);
  for (const [name, value] of Object.entries(attributes ?? {})) made.setAttribute(name, value);
  made.append(...children);
  return made;
}

/** Only touches the page when something differs, so that nothing jumps while someone reads or types. */
export function drawer(node, make) {
  let last = null;
  return (...values) => {
    const next = JSON.stringify(values);
    if (next === last) return;
    last = next;
    node.replaceChildren(...make(...values));
  };
}

export const quiet = (text) => element("span", { className: "quiet", textContent: text });

export const newTab = (href, text, ...rest) =>
  element("a", { href, target: "_blank", rel: "noopener noreferrer" }, text, ...rest);

export function button(name, onClick, className = "") {
  const made = element("button", { type: "button", className, textContent: name });
  made.addEventListener("click", onClick);
  return made;
}

/** Only an icon to see, with its name for a tooltip and a screen reader. */
export function iconButton(name, icon, onClick) {
  const made = button("", onClick, "icon");
  made.append(drawIcon(icon));
  rename(made, name);
  return made;
}

export function rename(node, name) {
  node.title = name;
  node.setAttribute("aria-label", name);
}

/** Moves inside the app, without loading it again. */
export function pageLink(href, navigate, properties, ...children) {
  const link = element("a", { href, ...properties }, ...children);
  link.addEventListener("click", (event) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(href);
  });
  return link;
}

let nextField = 0;

export function labelled(name, field) {
  nextField += 1;
  field.id = `task-board-${nextField}`;
  return element("div", { className: "labelled" }, element("label", { htmlFor: field.id, textContent: name }), field);
}

/** Leaves the cursor alone unless the words really differ. */
export function setValue(field, value) {
  if (field.value !== value) field.value = value;
  fit(field);
}

/** As tall as its text. */
export function fit(field) {
  field.style.height = "auto";
  if (field.scrollHeight) field.style.height = `${field.scrollHeight + 2}px`;
}

/** Being signed out ends with the next good answer. Other refusals are about what the owner tried. */
export const unlessSignedOut = (refusal) => (refusal?.error === SIGNED_OUT ? null : refusal);

/** What is wrong now comes before what went wrong earlier. */
export const troubleNow = (refusal, now, at) => (now ? [now, at] : [refusal, null]);

/** What went wrong, and how old what is still shown is. */
export function drawTrouble(trouble, at) {
  if (!trouble) return [];
  const box = element("p", { className: "trouble", attributes: { role: "alert" } }, trouble.message);
  // In another tab, because leaving this one would lose what was typed
  if (trouble.error === SIGNED_OUT) box.append(" ", newTab("/", "Sign in again"), ", then come back to this tab.");
  if (at) {
    const time = at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    box.append(` Last updated ${time}.`);
  }
  return [box];
}

// Icons

const SVG = "http://www.w3.org/2000/svg";
const ICONS = {
  close: ["M4 4l8 8M12 4l-8 8"],
  expand: ["M9.5 2.5h4v4M6.5 13.5h-4v-4M13.5 2.5l-4.5 4.5M2.5 13.5l4.5-4.5"],
  shrink: ["M13 7H9V3M3 9h4v4M9 7l4.5-4.5M7 9l-4.5 4.5"],
  outside: ["M6 3H3v10h10v-3M9 3h4v4M13 3L7.5 8.5"],
  archive: ["M2.5 3.5h11v3h-11zM3.5 6.5v6h9v-6M6.5 9h3"],
  down: ["M4 6.5l4 4 4-4"],
};

function drawSvg(className, ...shapes) {
  const svg = document.createElementNS(SVG, "svg");
  for (const [name, value] of Object.entries({ viewBox: "0 0 16 16", class: className, "aria-hidden": "true" })) {
    svg.setAttribute(name, value);
  }
  for (const [tag, attributes] of shapes) {
    const shape = document.createElementNS(SVG, tag);
    for (const [name, value] of Object.entries(attributes)) shape.setAttribute(name, value);
    svg.append(shape);
  }
  return svg;
}

export const drawIcon = (name) => drawSvg("line", ...ICONS[name].map((d) => ["path", { d }]));

// How far a task is, as a circle that fills up. Also in columns, by their titles
const TONES = {
  Backlog: "later",
  "To Do": "next",
  "In Progress": "working",
  Blocked: "yours",
  "In Review": "yours",
  "Needs you": "yours",
  Done: "done",
  Closed: "closed",
};
const ring = (more) => ["circle", { cx: 8, cy: 8, r: 5.5, ...more }];
const GLYPHS = {
  later: [ring({ "stroke-dasharray": "2.2 2.12" })],
  next: [ring()],
  working: [ring(), ["path", { d: "M8 5a3 3 0 0 1 0 6z", class: "solid" }]],
  yours: [ring({ class: "solid" }), ["path", { d: "M8 5.2v3.4M8 10.7v.1", class: "cut" }]],
  done: [ring({ class: "solid" }), ["path", { d: "M5.6 8.2l1.7 1.7 3.2-3.5", class: "cut" }]],
  closed: [ring(), ["path", { d: "M4.2 11.8l7.6-7.6" }]],
};

/** Someone may have added a status in Notion. The server puts it under Needs you. */
export const toneOf = (status) => TONES[status] ?? "yours";

export const drawGlyph = (tone) => drawSvg(`glyph ${tone}`, ...GLYPHS[tone]);
