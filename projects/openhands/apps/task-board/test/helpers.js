import { mock } from "node:test";
import { JSDOM } from "jsdom";

import { activate } from "../extension.js";

export const HOME = "/extensions/task-board/board";
const card = (id, title, status, note = "", taskId = "") => ({ id, taskId, title, status, note, tags: ["High"], canArchive: true });

export const LIST = {
  isOn: true,
  notice: "",
  view: { name: "For agents", url: "https://www.notion.so/tasks?v=1" },
  columns: [
    { title: "Backlog", drop: "Backlog", cards: [card("t2", "<img src=x onerror=alert(1)>", "Backlog")] },
    { title: "To Do", drop: "To Do", cards: [] },
    { title: "In Progress", drop: null, cards: [] },
    { title: "Needs you", drop: null, cards: [card("t1", "Date format", "Blocked", "Question", "HEX-7")] },
    { title: "Done", drop: "Done", cards: [] },
  ],
};
export const TASK = {
  id: "t1",
  title: "Date format",
  status: "Blocked",
  statuses: ["Blocked", "Backlog", "To Do", "In Review", "Done"],
  statusHints: { "To Do": "An agent starts on it" },
  text: "Pick one",
  readOnlyText: null,
  version: "v1",
  pullRequest: "https://github.com/o/r/pull/7",
  conversation: null,
  notionUrl: "https://www.notion.so/t1",
  attributes: [{ name: "Priority", values: [{ text: "High", link: null, isTag: true }] }],
  isArchived: false,
  canArchive: true,
  archiveHint: "",
  messages: [
    {
      id: "c1",
      author: "Agent",
      isAgent: true,
      writtenAt: "2027-01-05T09:00:00+00:00",
      text: "Well, <script>A or B?</script> [docs](<https://example.com/>)",
    },
  ],
  reply: { isOpen: true, hint: "The agent carries on within a minute." },
  approve: { isOpen: false, hint: "" },
};
export const DOWN = { error: "unavailable", message: "Notion can't be reached. Try again." };

/** Lets finished requests reach the page. */
export async function settle() {
  for (let i = 0; i < 20; i += 1) await Promise.resolve();
}

export async function pass(ms) {
  mock.timers.tick(ms);
  await settle();
}

/** OpenHands with the App on, and a server that answers with what `answers` says for each kind of request. */
export function start() {
  mock.timers.enable({ apis: ["setInterval", "setTimeout", "Date"], now: new Date("2027-01-05T10:00:00Z") });
  const { window } = new JSDOM("<main></main>", { url: `https://openhands.test${HOME}`, pretendToBeVisual: true });
  // jsdom has no windows over a page
  window.HTMLDialogElement.prototype.showModal ??= function showModal() {
    this.open = true;
  };
  window.HTMLDialogElement.prototype.close ??= function close() {
    this.open = false;
  };
  Object.defineProperty(globalThis, "document", { value: window.document, configurable: true, writable: true });
  const world = {
    window,
    asked: [],
    visited: [],
    answers: { list: { ok: LIST }, read: { ok: TASK }, move: { ok: {} }, save: { ok: TASK }, reply: { ok: TASK }, approve: { ok: TASK }, archive: { ok: {} }, archived: { ok: { cards: [] } }, pulls: { ok: { pulls: [] } }, view: { ok: {} }, project: { ok: {} } },
    of: (kind) => world.asked.filter((request) => request.do === kind),
  };
  globalThis.fetch = async (url, { method, headers, body, signal }) => {
    const request = JSON.parse(body);
    world.asked.push(request);
    world.sentTo = { url, method, type: headers["Content-Type"] };
    const cut = new Promise((_, reject) => {
      signal?.addEventListener("abort", () => reject(signal.reason), { once: true });
    });
    const answer = await Promise.race([world.answers[request.do], cut]);
    if (answer instanceof Error) throw answer;
    if (answer instanceof Response) return answer;
    return new Response(JSON.stringify(answer));
  };
  const pages = new Map();
  const turnOff = activate({
    apiVersion: "1",
    registerPage(id, mount) {
      pages.set(id, mount);
      return () => pages.delete(id);
    },
  });
  let close = null;
  world.pages = pages;
  world.leave = () => {
    close?.();
    close = null;
  };
  /** As OpenHands does it: every address gets a new mount in an empty container. */
  world.open = async (path = "") => {
    world.leave();
    const container = window.document.querySelector("main");
    container.replaceChildren();
    close = pages.get("board")({ container, path, navigate: (to) => world.visited.push(to) });
    await settle();
  };
  world.stop = () => {
    world.leave();
    turnOff();
    mock.timers.reset();
  };
  world.find = (selector) => window.document.querySelector(selector);
  world.all = (selector) => [...window.document.querySelectorAll(selector)];
  world.text = () => window.document.querySelector("main").textContent;
  world.button = (name) => world.all("button").find((button) => (button.ariaLabel ?? button.textContent) === name);
  world.field = (name) => {
    const named = world.all("textarea").find(({ ariaLabel }) => ariaLabel?.startsWith(name));
    if (named) return named;
    const label = world.all("label").find(({ textContent }) => textContent === name);
    return window.document.getElementById(label.htmlFor);
  };
  world.type = (name, value) => {
    const field = world.field(name);
    field.value = value;
    field.dispatchEvent(new window.Event("input", { bubbles: true }));
  };
  world.click = async (name) => {
    world.button(name).click();
    await settle();
  };
  world.hide = (isHidden) => {
    Object.defineProperty(window.document, "hidden", { value: isHidden, configurable: true });
    window.document.dispatchEvent(new window.Event("visibilitychange"));
  };
  return world;
}

/** An answer that arrives when the test says so. */
export function later() {
  let answer;
  const promise = new Promise((resolve) => {
    answer = resolve;
  });
  return { promise, answer };
}
