// What the owner typed and hasn't saved or sent. Kept as long as OpenHands is open.

export const EMPTY = {};

export const withoutEdit = ({ reply, after }) => ({ reply, after });
export const withoutReply = ({ title, text, base }) => ({ title, text, base });

/** Only what differs from the task, or null. */
export function changesOf(draft, task) {
  const title = draft.title?.trim();
  const text = draft.text?.trim();
  const changes = {
    ...(title !== undefined && title !== task.title && { title }),
    ...(text !== undefined && text !== task.text && { text }),
  };
  return Object.keys(changes).length > 0 ? changes : null;
}

/** Whether the edit has arrived, though perhaps its answer hasn't. */
export const isSaved = ({ base, ...draft }, task) =>
  Boolean(base) && (base.title !== task.title || base.text !== task.text) && !changesOf(draft, task);

export const excess = (text, most) => {
  const over = [...text.trim()].length - most;
  return over > 0 ? `${over} character${over === 1 ? "" : "s"} too long.` : "";
};

/** Whether someone else changed the words being edited. Not if they are now the same. */
export function isOutdated({ base, title, text }, task) {
  if (!base) return false;
  const isNew = (now, before, mine = before) => now !== before && now !== mine?.trim();
  return isNew(task.title, base.title, title) || isNew(task.text, base.text, text);
}
