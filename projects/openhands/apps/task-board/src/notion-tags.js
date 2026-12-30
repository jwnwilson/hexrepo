// Notion writes some of its text as tags of its own, such as <code> and <callout>. This
// finds them for the markdown parser. Any other tag stays the text it is.
// https://developers.notion.com/guides/data-apis/notion-flavored-markdown

const BOXES = ["callout", "toggle", "quote", "ul", "ol", "li", "todo", "columns", "column", "tabs", "tab", "mail", "synced-block", "synced-block-reference", "meeting-notes", "meeting-notes-section-notes", "meeting-notes-section-summary", "meeting-notes-section-transcript"];
const LINES = ["p", "h1", "h2", "h3", "h4"];
const REFERENCES = ["file", "pdf", "audio", "video", "bookmark", "embed", "page", "folder", "database", "external_object_instance", "mention", "link-preview", "unknown"];
const MARKS = ["b", "i", "s", "u", "span"];
const INLINE = [...MARKS, ...REFERENCES, "code", "br", "date", "image", "equation", "table-of-contents", "custom-block"];
const BLOCK = [...BOXES, ...LINES, "table"];

const ATTRIBUTES = String.raw`(?:\s(?:"[^"]*"|[^"<>])*)?`;
const opening = (names) => new RegExp(String.raw`^<(${names.join("|")})(${ATTRIBUTES})>`);
const IS_INLINE = opening(INLINE);
const IS_BLOCK = opening(BLOCK);
// Looks no further than the end of the paragraph, which an empty line is
const NEXT_BLOCK = new RegExp(String.raw`\n[ \t]*(?:\n|(<(?:${BLOCK.join("|")})[\s/>]))`, "g");

// Without these limits, odd text could hold up the page for a minute
const MAX_DEPTH = 50; // Of one tag inside itself
const MAX_FALSE_STARTS = 20; // In one paragraph
const ESCAPED = String.raw`\\[\s\S]`;
const FENCED = String.raw`(\x60{3,})[\s\S]*?\1`;
const TICKED = String.raw`(?<!\x60)(\x60{1,2})(?!\x60)[^\n]*?[^\x60\n]\2(?!\x60)`;
const LITERAL = `${ESCAPED}|${FENCED}|${TICKED}|<code>[\\s\\S]*?</code>`;
const IS_EMPTY_LINE = /^<p\s*\/>$/;

const attributesOf = (text) =>
  Object.fromEntries([...text.matchAll(/([\w-]+)="([^"]*)"/g)].map(([, name, value]) => [name, value]));

/** The tag that `source` starts with, up to its own end, or nothing if it has none. */
function tagAt(source, pattern) {
  const [start, name, inside = ""] = pattern.exec(source) ?? [];
  if (!start) return undefined;
  const tag = { name, attributes: attributesOf(inside), body: "", raw: start };
  if (inside.endsWith("/") || name === "br") return tag;
  const end = endOf(source, start.length, name);
  return end && { ...tag, body: source.slice(start.length, end.from), raw: source.slice(0, end.to) };
}

/** The text in each of these tags. One that never ends goes on to the end, so nothing is lost. */
function partsOf(source, names) {
  const next = new RegExp(`<(${names})(${ATTRIBUTES})>`, "g");
  const parts = [];
  for (let found = next.exec(source); found; found = next.exec(source)) {
    const from = next.lastIndex;
    const isEmpty = found[2].endsWith("/");
    const end = isEmpty ? { from, to: from } : endOf(source, from, found[1]) ?? { from: source.length, to: source.length };
    parts.push(source.slice(from, end.from));
    next.lastIndex = end.to;
  }
  return parts;
}

/** Skips code, where a tag is only text, and tags of the same name inside this one. */
function endOf(source, from, name) {
  const next = new RegExp(name === "code" ? "(</code>)" : `${LITERAL}|(</${name}>)|<${name}${ATTRIBUTES}>`, "g");
  next.lastIndex = from;
  let depth = 1;
  for (let found = next.exec(source); found; found = next.exec(source)) {
    if (found.at(-1)) depth -= 1;
    else if (found[0].startsWith(`<${name}`) && name !== "code" && !found[0].endsWith("/>")) depth += 1;
    if (depth > MAX_DEPTH) return undefined;
    if (depth === 0) return { from: found.index, to: next.lastIndex };
  }
  return undefined;
}

const inline = {
  name: "notionInline",
  level: "inline",
  tokenizer(source) {
    const tag = tagAt(source, IS_INLINE);
    if (!tag) return undefined;
    if (["code", "equation"].includes(tag.name)) return { type: "notion", ...tag, tokens: [] };
    // A name is only text, even with signs in it
    const tokens = tag.name === "mention" ? [{ type: "text", raw: tag.body, text: tag.body }] : this.lexer.inlineTokens(tag.body);
    return { type: "notion", ...tag, tokens: tag.body ? tokens : [] };
  },
};

/** Where a paragraph stops for a block. One that never ends is part of the paragraph. */
function nextBlock(source) {
  let tries = 0;
  for (const { 0: found, 1: start, index } of source.matchAll(NEXT_BLOCK)) {
    tries += 1;
    if (!start || tries > MAX_FALSE_STARTS) return undefined;
    if (tagAt(source.slice(index + found.length - start.length), IS_BLOCK)) return index;
  }
  return undefined;
}

const block = {
  name: "notionBlock",
  level: "block",
  start: nextBlock,
  tokenizer(source) {
    const margin = /^[ \t]*/.exec(source)[0];
    const tag = tagAt(source.slice(margin.length), IS_BLOCK);
    if (!tag) return undefined;
    const token = { type: "notion", ...tag, raw: margin + tag.raw };
    if (tag.name === "table") return { ...token, ...tableOf(tag, this.lexer) };
    if (LINES.includes(tag.name)) return { ...token, tokens: this.lexer.inlineTokens(tag.body.trim()) };
    // The title is the first line of the body, and the rest follows an empty line
    const [title, ...rest] = tag.name === "toggle" ? tag.body.trim().split(/\n[ \t]*\n/) : [null, tag.body];
    return {
      ...token,
      ...(title !== null && { title: this.lexer.inlineTokens(IS_EMPTY_LINE.test(title) ? "" : title) }),
      tokens: this.lexer.blockTokens(rest.join("\n\n").trim(), []),
    };
  },
};

function tableOf({ body, attributes }, lexer) {
  const rows = partsOf(body, "tr").map((row) =>
    partsOf(row, "td|th").map((cell) => ({ tokens: lexer.inlineTokens(cell.trim()) })),
  );
  const hasHeader = attributes["header-row"] === "true";
  return { header: hasHeader ? rows[0] ?? [] : [], rows: hasHeader ? rows.slice(1) : rows };
}

export const NOTION_TAGS = [inline, block];
