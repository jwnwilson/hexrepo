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
