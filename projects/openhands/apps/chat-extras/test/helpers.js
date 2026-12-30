import { JSDOM } from "jsdom";

const GLOBALS = ["document", "location", "MutationObserver", "requestAnimationFrame", "cancelAnimationFrame"];

/** jsdom has the dialog element, but can't open or close it. */
function addDialogs(window) {
  Object.assign(window.HTMLDialogElement.prototype, {
    showModal() {
      this.open = true;
    },
    close() {
      this.open = false;
      this.dispatchEvent(new window.Event("close"));
    },
  });
}

/** Stands in for OpenHands' page: a list of messages and the message box. */
export function openPage(path = "/conversations/c1") {
  const { window } = new JSDOM(
    `<main id="chat"></main><div data-testid="interactive-chat-box"><p>box</p></div>`,
    { url: `https://openhands.test${path}`, pretendToBeVisual: true },
  );
  for (const name of GLOBALS) {
    const value = window[name];
    const bound = name.endsWith("Frame") ? value.bind(window) : value;
    Object.defineProperty(globalThis, name, { value: bound, configurable: true, writable: true });
  }
  addDialogs(window);
  return {
    window,
    chatBox: window.document.querySelector('[data-testid="interactive-chat-box"]'),
    /** Moves to another conversation the way the page does, without reloading. */
    goTo(next) {
      window.history.pushState({}, "", next);
      window.document.querySelector("#chat").replaceChildren();
      window.document.querySelector("#chat").append(window.document.createElement("p"));
    },
    addMessage(role, html) {
      const message = window.document.createElement("article");
      message.dataset.testid = `${role}-message`;
      message.innerHTML = html;
      window.document.querySelector("#chat").append(message);
      return message;
    },
  };
}

/** Long enough for a few of the page's frames and any finished requests. */
export const settle = () => new Promise((resolve) => setTimeout(resolve, 80));

/** Stands in for what OpenHands gives an App. */
export function fakeHost() {
  const listeners = new Map();
  const panels = [];
  const host = {
    apiVersion: "1",
    sent: [],
    stopped: [],
    requests: [],
    workingDir: "/work/repo",
    send: async () => {},
    request: async () => {},
    registerConversationPanel(panel) {
      panels.push(panel);
      return () => panels.splice(panels.indexOf(panel), 1);
    },
    conversation: {
      watch(id, listener) {
        listeners.set(id, listener);
        return () => {
          listeners.delete(id);
          host.stopped.push(id);
        };
      },
      async send(id, text) {
        host.sent.push([id, text]);
        await host.send();
      },
    },
    agentServer: {
      async request({ method = "GET", path }) {
        host.requests.push(`${method} ${path}`);
        const answer = await host.request(path);
        return answer ?? { workspace: { working_dir: host.workingDir } };
      },
    },
    emit: (id, item) => listeners.get(id)?.(item),
    panels,
    openPanel(conversationId, id = "replies") {
      const container = document.createElement("div");
      document.body.append(container);
      const close = panels.find((panel) => panel.id === id).mount({ container, conversationId });
      return { container, close };
    },
  };
  return host;
}

let nextId = 0;
export const agentSays = (text) => ({ type: "message", id: `m${nextId++}`, role: "agent", text });
export const userSays = (text) => ({ type: "message", id: `m${nextId++}`, role: "user", text });
export const status = (value) => ({ type: "status", status: value });
export const withReplies = (...list) => agentSays(`Done.\n<!-- suggestions: ${JSON.stringify(list)} -->`);
