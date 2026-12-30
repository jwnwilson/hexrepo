// Notion's own tags as elements. Colours are left out: they don't fit both themes.

import { element, newTab, quiet } from "./dom.js";

const IS_WEB = /^https?:\/\//i;
const IS_EMOJI = /\p{Extended_Pictographic}/u; // Others are names of Notion's own icons
const AS = { b: "strong", i: "em", s: "del", u: "u", ul: "ul", ol: "ol", quote: "blockquote" };

/** `draw` has what markdown.js draws itself. */
export function drawNotion({ name, attributes, body, tokens, title, header, rows }, draw) {
  const inside = () => draw.all(tokens);
  switch (name) {
    case "code":
    case "equation":
      return [element("code", { textContent: body })];
    case "br":
      return [element("br")];
    case "b":
    case "i":
    case "s":
    case "u":
    case "ul":
    case "quote":
      return [element(AS[name], {}, ...inside())];
    case "ol":
      return [element("ol", { type: { a: "a", i: "i" }[attributes.type] ?? "1" }, ...inside())];
    case "li":
      return [element("li", {}, ...inside())];
    case "todo":
      return [element("div", { className: "todo" }, checkbox(attributes.checked === "true"), element("div", {}, ...inside()))];
    case "span":
      return inside();
    case "p":
      return tokens.length > 0 ? [element("p", {}, ...inside())] : [];
    case "h1":
    case "h2":
    case "h3":
    case "h4":
      return [element(`h${Number(name[1]) + 2}`, {}, ...inside())];
    case "callout":
      return [drawCallout(attributes.icon, inside())];
    case "toggle":
      return [element("details", {}, element("summary", {}, ...draw.all(title)), element("div", { className: "nested" }, ...inside()))];
    case "columns":
      return [element("div", { className: "side-by-side" }, ...inside())];
    case "table":
      return draw.table({ header, rows });
    case "image":
      return draw.image({ href: attributes.source ?? "", text: body });
    case "date":
      return [dateOf(attributes)];
    case "table-of-contents":
      return [];
    case "custom-block":
    case "unknown":
      return [quiet("(Only shown in Notion)")];
    default:
      return "source" in attributes || "url" in attributes ? drawReference(name, attributes, inside()) : drawBox(inside());
  }
}

const checkbox = (checked) => element("input", { type: "checkbox", checked, disabled: true });
const drawBox = (nodes) => [element("div", { className: "nested" }, ...nodes)];

function drawCallout(icon = "", nodes) {
  const picture = IS_EMOJI.test(icon) ? [element("span", { textContent: icon })] : [];
  return element("div", { className: "callout" }, ...picture, element("div", { className: "nested" }, ...nodes));
}

/** A file, page, person or link. Notion's own addresses, such as user://, can't be opened. */
function drawReference(name, { source, url }, nodes) {
  if (name.startsWith("synced-block") || name.startsWith("meeting-notes")) return drawBox(nodes);
  const address = [url, source].find((one) => IS_WEB.test(one ?? ""));
  const words = nodes.length > 0 ? nodes : [address ?? `(${name.replaceAll(/[-_]/g, " ")})`];
  return address ? [newTab(address, "", ...words)] : words;
}

function dateOf({ start = "", end, "start-time": startTime, "end-time": endTime }) {
  const from = [dayOf(start), startTime].filter(Boolean).join(" ");
  const to = [end && end !== start ? dayOf(end) : "", endTime].filter(Boolean).join(" ");
  return to ? `${from} to ${to}` : from;
}

function dayOf(text) {
  const day = new Date(`${text}T00:00:00Z`);
  return Number.isNaN(day.getTime()) ? text : day.toLocaleDateString([], { dateStyle: "long", timeZone: "UTC" });
}
