// What the agent and the owner said, and saying more.

import { changesOf, excess, withoutReply } from "./drafts.js";
import { button, drawer, element, quiet, setValue } from "./dom.js";
import { drawMarkdown } from "./markdown.js";

const MAX_REPLY = 1900; // As in board.py

export function messagesOf() {
  const list = element("div", { className: "messages" });
  const draw = drawer(list, (messages) => (messages.length > 0 ? messages.map(drawMessage) : [quiet("No messages yet.")]));
  return {
    nodes: [element("section", {}, element("h3", { textContent: "Messages" }), list)],
    draw: (task) => draw(task.messages),
  };
}

function drawMessage({ author, isAgent, writtenAt, text, parts = [] }) {
  const time = new Date(writtenAt).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  // An older server doesn't say which messages are the agent's
  const className = (isAgent ?? author === "Agent") ? "message" : "message mine";
  return element(
    "article",
    { className },
    element("p", { className: "by" }, element("strong", { textContent: author }), " ", quiet(time)),
    drawMarkdown(text ?? parts.map((part) => part.text).join("")), // An older server only has parts
  );
}

export function replyOf({ kept, setDraft, send }) {
  let task = null;
  const box = element("textarea", { rows: 1, placeholder: "Reply to the agent", attributes: { "aria-label": "Reply" } });
  const hint = element("p", { className: "quiet" });
  const post = () => {
    // The same for every try with the same words, so that the server can tell
    // whether an earlier one arrived
    const { reply, after = task.messages.at(-1)?.id ?? null } = kept.draft;
    kept.draft = { ...kept.draft, after };
    send({ do: "reply", text: reply, after }, withoutReply);
  };
  const submit = button("Send", post, "primary");
  box.addEventListener("input", () => {
    const { reply = "", after } = kept.draft;
    const isSame = box.value.trim() === reply.trim();
    setDraft({ ...withoutReply(kept.draft), reply: box.value, ...(isSame && { after }) });
  });
  box.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !submit.disabled) post();
  });
  const bar = element("div", { className: "bar reply" }, box, submit, hint);

  return {
    bar,
    draw(next) {
      task = next;
      const reply = kept.draft.reply ?? "";
      // The agent would carry on with the old text
      bar.hidden = changesOf(kept.draft, task) !== null;
      box.hidden = !task.reply.isOpen;
      submit.hidden = !task.reply.isOpen;
      box.readOnly = kept.isBusy;
      setValue(box, reply);
      const problemNow = excess(reply, MAX_REPLY);
      hint.textContent = problemNow || task.reply.hint;
      submit.disabled = !task.reply.isOpen || kept.isBusy || reply.trim() === "" || problemNow !== "";
    },
  };
}
