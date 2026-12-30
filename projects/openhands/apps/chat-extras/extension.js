// Runs inside OpenHands' page. It relies on two places there, which
// "make check-canvas" looks for in a new release: the message box and the
// agent's messages. Everything else goes through OpenHands' App features.

const MAX_SUGGESTIONS = 3;
const MAX_LENGTH = 120;
const SUGGESTIONS = /<!-- suggestions: ((?:(?!-->).)*) -->\s*$/;

/** The replies Claude hid at the end of a message, or none if any is wrong. */
export function parseSuggestions(text) {
  const found = SUGGESTIONS.exec(text);
  if (!found) return [];
  let list;
  try {
    list = JSON.parse(found[1]);
  } catch {
    return [];
  }
  if (!Array.isArray(list) || list.length > MAX_SUGGESTIONS) return [];
  if (!list.every((item) => typeof item === "string")) return [];
  const trimmed = list.map((item) => item.trim());
  const isValid = trimmed.every((item) => item && item.length <= MAX_LENGTH);
  return isValid ? trimmed : [];
}

/** Where an image is inside the workspace, or null if it is anywhere else. */
export function workspacePath(src, workingDir) {
  if (!src || src.startsWith("//") || /^[a-z][a-z0-9+.-]*:/i.test(src)) return null;
  let path;
  try {
    path = decodeURIComponent(src);
  } catch {
    return null;
  }
  const root = `${workingDir.replace(/\/+$/, "")}/`;
  if (path.startsWith("/")) {
    if (!path.startsWith(root)) return null;
    path = path.slice(root.length);
  }
  const parts = [];
  for (const part of path.split("/")) {
    if (part === "..") {
      if (parts.length === 0) return null;
      parts.pop();
    } else if (part && part !== ".") {
      parts.push(part);
    }
  }
  return parts.join("/") || null;
}

export function imageUrl(conversationId, path) {
  const encoded = path.split("/").map(encodeURIComponent).join("/");
  return `/api/conversations/${encodeURIComponent(conversationId)}/workspace/${encoded}`;
}

export function conversationIdFrom(pathname) {
  const found = /^(?!.*\/shared\/).*\/conversations\/([0-9a-f-]+)(?:\/|$)/i.exec(pathname);
  return found ? found[1] : null;
}

const NAME = "chat-extras";
const CHAT_BOX = '[data-testid="interactive-chat-box"]';
const AGENT_MESSAGE = '[data-testid="agent-message"]';
const SEND_FAILED = "Couldn't send. Try again.";
const STYLES = `
[data-chat-extras="replies"] { display: flex; flex-wrap: wrap; gap: 8px; }
${CHAT_BOX} > [data-chat-extras="replies"] { padding: 0 0 8px; }
[data-chat-extras="panel"] { padding: 16px; color: var(--oh-muted, #a3b0c4); font-size: 14px; }
[data-chat-extras="replies"] button {
  max-width: 100%; padding: 6px 12px; border-radius: 8px; cursor: pointer;
  border: 1px solid var(--oh-border, #3a4152); background: var(--oh-surface-raised, #2c313f);
  color: var(--oh-foreground, #eef2f7); font: inherit; font-size: 14px; text-align: left;
  overflow-wrap: anywhere;
}
[data-chat-extras="replies"] button:hover { background: var(--oh-interactive-hover, #363c4c); }
[data-chat-extras="replies"] button:focus-visible { outline: 2px solid var(--oh-focus, #8ab4f8); }
[data-chat-extras="replies"] button:disabled { cursor: not-allowed; opacity: 0.6; }
[data-chat-extras="replies"] [role="alert"] {
  flex-basis: 100%; margin: 0; color: var(--oh-danger, #ff8080); font-size: 14px;
}`;

const report = (message, error) => console.error(`${NAME}: ${message}`, error);

function element(tag, properties = {}, ...children) {
  const created = Object.assign(document.createElement(tag), properties);
  created.append(...children);
  return created;
}

/** Follows one conversation, and knows which replies to offer in it. */
function followReplies(host, id, onChange) {
  let state = { suggestions: [], status: null, isSending: false, error: null };
  let isStopped = false;
  // Changes with everything the agent or user does. Starts from the time, so
  // that it also differs after a reload.
  let version = Date.now();
  const update = (changes) => {
    state = { ...state, ...changes };
    if (!isStopped) onChange();
  };

  const onItem = (item) => {
    version += 1;
    if (item.type === "status") {
      update({ status: item.status });
    } else if (item.type === "message") {
      const suggestions = item.role === "agent" ? parseSuggestions(item.text) : [];
      update({ suggestions, error: null });
    }
  };

  const send = async (text) => {
    if (state.isSending) return;
    update({ isSending: true, error: null });
    const offered = state.suggestions;
    try {
      await host.conversation.send(id, text);
      // The answer may already be here, with replies of its own
      const isAnswered = state.suggestions !== offered;
      update({ isSending: false, ...(isAnswered ? {} : { suggestions: [] }) });
    } catch (error) {
      report("could not send a reply", error);
      update({ isSending: false, error: SEND_FAILED });
    }
  };

  let stopWatching = () => {};
  try {
    stopWatching = host.conversation.watch(id, onItem);
  } catch (error) {
    report("could not follow the conversation", error);
  }
  return {
    id,
    version: () => version,
    offered: () => (state.status === "idle" ? state : { ...state, suggestions: [] }),
    send,
    stop() {
      isStopped = true;
      stopWatching();
    },
  };
}

const mayNeedWorkspace = (src) => !/^([a-z][a-z0-9+.-]*:|\/\/|\/api\/|$)/i.test(src);

/**
 * Points images in one conversation's agent messages at its workspace.
 *
 * The version is part of the address. Without it, the browser would show the
 * old picture again after the agent replaced a file.
 */
function followImages(host, id, getVersion, onReady) {
  let workingDir = null;
  let isAsking = false;
  let isStopped = false;
  // After a failure, wait for another message before asking again
  let failedAt = null;
  let isRenewing = false;
  const waiting = new Set();
  const retried = new WeakSet();

  // Sets the cookie that lets the page load files from a workspace
  const openWorkspace = () =>
    host.agentServer.request({ method: "POST", path: "/api/auth/workspace-session" });

  const ask = async (messageCount) => {
    isAsking = true;
    try {
      const { workspace } = await host.agentServer.request({ path: `/api/conversations/${id}` });
      await openWorkspace();
      workingDir = workspace.working_dir;
    } catch (error) {
      failedAt = messageCount;
      report("could not open the workspace for images", error);
    }
    isAsking = false;
    // Checks the open conversation first, which may have changed by now
    if (!isStopped) onReady();
  };

  const sync = () => {
    if (isStopped || isAsking) return;
    if (waiting.size > 0 && countMessages() !== failedAt) renew();
    const images = [...document.querySelectorAll(`${AGENT_MESSAGE} img`)]
      .map((image) => ({ image, src: image.getAttribute("src") ?? "" }))
      .filter(({ src }) => mayNeedWorkspace(src));
    if (images.length === 0) return;
    if (workingDir === null) {
      const messageCount = countMessages();
      if (messageCount !== failedAt) ask(messageCount);
      return;
    }
    for (const { image, src } of images) {
      const path = workspacePath(src, workingDir);
      if (path) image.setAttribute("src", `${imageUrl(id, path)}?v=${getVersion()}`);
    }
  };

  const isShown = (src) => src.startsWith(imageUrl(id, ""));
  const countMessages = () => document.querySelectorAll(AGENT_MESSAGE).length;

  // OpenHands forgets who may load images when it restarts. Each image gets
  // one more try, so that a missing file can't cause a loop.
  const renew = async () => {
    if (isRenewing) return;
    isRenewing = true;
    const messageCount = countMessages();
    try {
      await openWorkspace();
      if (!isStopped) retryWaiting();
    } catch (error) {
      failedAt = messageCount;
      report("could not open the workspace for images again", error);
    }
    isRenewing = false;
  };

  const retryWaiting = () => {
    const images = [...waiting];
    waiting.clear();
    for (const image of images) {
      // The page may have redrawn it. Then sync changes the address instead.
      const src = image.getAttribute("src") ?? "";
      if (!isShown(src)) continue;
      retried.add(image);
      image.setAttribute("src", `${src}${src.includes("?") ? "&" : "?"}retry=1`);
    }
  };

  const onError = ({ target: image }) => {
    if (!image.matches?.(`${AGENT_MESSAGE} img`) || retried.has(image)) return;
    if (!isShown(image.getAttribute("src") ?? "")) return;
    waiting.add(image);
    renew();
  };
  // These events don't bubble, so this has to catch them on the way down
  document.addEventListener("error", onError, true);

  return {
    sync,
    stop() {
      isStopped = true;
      document.removeEventListener("error", onError, true);
    },
  };
}

/** The buttons, or null when there is nothing to offer. */
function drawReplies(replies) {
  const { suggestions, isSending, error } = replies.offered();
  if (suggestions.length === 0) return null;
  const buttons = suggestions.map((text) =>
    element("button", {
      type: "button",
      textContent: text,
      disabled: isSending,
      onclick: () => replies.send(text),
    }),
  );
  const row = element("div", {}, ...buttons);
  row.dataset.chatExtras = "replies";
  if (error) {
    const alert = element("p", { textContent: error });
    alert.setAttribute("role", "alert");
    row.append(alert);
  }
  return row;
}

export function activate(host) {
  if (host.apiVersion !== "1") throw new Error(`${NAME} needs host API 1`);

  const panels = new Set();
  let replies = null;
  let images = null;
  let row = null;
  let frame = null;

  const drawPanel = ({ container, conversationId }) => {
    const drawn = replies?.id === conversationId ? drawReplies(replies) : null;
    const panel = element("div", {}, drawn ?? "No suggested replies.");
    panel.dataset.chatExtras = "panel";
    container.replaceChildren(panel);
  };

  const placeRow = () => {
    const chatBox = document.querySelector(CHAT_BOX);
    if (row && chatBox && row.parentElement !== chatBox) chatBox.prepend(row);
  };

  const draw = () => {
    row?.remove();
    row = replies ? drawReplies(replies) : null;
    placeRow();
    panels.forEach(drawPanel);
  };

  const sync = () => {
    const id = conversationIdFrom(location.pathname);
    if (id !== (replies?.id ?? null)) {
      replies?.stop();
      images?.stop();
      replies = null;
      images = id ? followImages(host, id, () => replies.version(), sync) : null;
      // Draws only once it is assigned: the history arrives while it starts
      if (id) replies = followReplies(host, id, () => replies && draw());
      draw();
    }
    placeRow();
    images?.sync();
  };

  const observer = new MutationObserver(() => {
    frame ??= requestAnimationFrame(() => {
      frame = null;
      sync();
    });
  });

  const styles = element("style", { textContent: STYLES });
  styles.dataset.chatExtras = "styles";
  document.head.append(styles);

  const removePanel = host.registerConversationPanel?.({
    id: "replies",
    title: "Replies",
    mount(panel) {
      panels.add(panel);
      drawPanel(panel);
      return () => {
        panels.delete(panel);
        panel.container.replaceChildren();
      };
    },
  });

  sync();
  observer.observe(document.body, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["src"],
  });

  return () => {
    observer.disconnect();
    if (frame !== null) cancelAnimationFrame(frame);
    replies?.stop();
    images?.stop();
    row?.remove();
    styles.remove();
    removePanel?.();
  };
}
