// Markdown as elements. It comes from Notion and from agents, so nothing in it may
// become HTML: the parser only names the parts, and every element is made here.

import { Marked } from "marked";

import { drawNotion } from "./draw-notion.js";
import { element, newTab } from "./dom.js";
import { NOTION_TAGS } from "./notion-tags.js";

const parser = new Marked({
  gfm: true,
  breaks: true, // Notion ends a paragraph with one new line
  extensions: NOTION_TAGS,
  tokenizer: { html: () => undefined }, // Or a line with a tag would hide the markdown in it
});
const IS_WEB = /^https?:\/\//i;
const IS_SAFE_IMAGE = /^https:\/\//i;
const ENTITIES = { "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'", "&nbsp;": "\u00a0" };

const decode = (text) => text.replace(/&(?:amp|lt|gt|quot|#39|nbsp);/g, (found) => ENTITIES[found]);

export function drawMarkdown(text) {
  return element("div", { className: "written" }, ...drawOrShow(text));
}

/** The parser gives up on very deep nesting. Then the text shows as it was typed. */
function drawOrShow(text) {
  try {
    return drawAll(parser.lexer(text));
  } catch (error) {
    console.warn("Can't draw this markdown", error);
    return [element("p", { textContent: text })];
  }
}

const drawAll = (tokens = []) => tokens.flatMap(draw);
const wrap = (tag) => ({ tokens }) => [element(tag, {}, ...drawAll(tokens))];

const KINDS = {
  space: () => [],
  def: () => [],
  br: () => [element("br")],
  hr: () => [element("hr")],
  paragraph: wrap("p"),
  blockquote: wrap("blockquote"),
  strong: wrap("strong"),
  em: wrap("em"),
  del: wrap("del"),
  // The page has its own h1 and h2
  heading: ({ depth, tokens }) => [element(`h${Math.min(depth + 2, 6)}`, {}, ...drawAll(tokens))],
  code: ({ text }) => [element("pre", { tabIndex: 0 }, element("code", { textContent: text }))],
  codespan: ({ text }) => [element("code", { textContent: text })],
  checkbox: ({ checked }) => [element("input", { type: "checkbox", checked, disabled: true }), " "],
  list: drawList,
  table: drawTable,
  link: drawLink,
  image: drawImage,
  notion: (token) => drawNotion(token, { all: drawAll, image: drawImage, table: drawTable }),
  text: ({ text, tokens }) => (tokens ? drawAll(tokens) : [decode(text)]),
};

/** Anything unknown, HTML included, shows as the text it is. */
function draw(token) {
  const make = Object.hasOwn(KINDS, token.type) ? KINDS[token.type] : ({ text, raw }) => [text ?? raw];
  return make(token);
}

function drawList({ ordered, start, items }) {
  const drawn = items.map(({ task, tokens }) => element("li", { className: task ? "task" : "" }, ...drawAll(tokens)));
  return [element(ordered ? "ol" : "ul", ordered ? { start: Number(start) || 1 } : {}, ...drawn)];
}

function drawTable({ header, rows }) {
  const row = (tag) => (cells) =>
    element("tr", {}, ...cells.map(({ tokens }) => element(tag, {}, ...drawAll(tokens))));
  const table = element(
    "table",
    {},
    ...(header.length > 0 ? [element("thead", {}, row("th")(header))] : []),
    element("tbody", {}, ...rows.map(row("td"))),
  );
  return [element("div", { className: "wide", tabIndex: 0 }, table)];
}

function drawLink({ href, tokens }) {
  if (!IS_WEB.test(href)) return drawAll(tokens);
  return [newTab(href, "", ...drawAll(tokens))];
}

/**
 * Pictures load by themselves, with the owner's login if they are on one of our own
 * addresses. One to sign out, for example, would do so each time the task is opened.
 */
function isOurs(href) {
  const { hostname } = document.location;
  const domain = hostname.split(".").length > 2 ? hostname.slice(hostname.indexOf(".") + 1) : hostname;
  return `.${new URL(href).hostname}`.endsWith(`.${domain}`);
}

/** The picture opens in full in a new tab. One that can't be shown leaves a link. */
function drawImage({ href, text }) {
  const name = decode(text) || "Image";
  if (!IS_SAFE_IMAGE.test(href) || !URL.canParse(href)) return [name];
  if (isOurs(href)) return [newTab(href, name)];
  const image = element("img", { alt: name, loading: "lazy", referrerPolicy: "no-referrer", src: href });
  const link = newTab(href, image);
  image.addEventListener("error", () => link.replaceChildren(`${name} (the image can't be shown here)`));
  return [link];
}
