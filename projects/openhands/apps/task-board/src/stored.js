// What the owner chose, kept in this browser. It can refuse to store anything: then a
// choice lasts until the page is left.

export function remembered(key) {
  try {
    return document.defaultView.localStorage.getItem(key);
  } catch {
    return null;
  }
}

/** `null` forgets it. */
export function remember(key, value) {
  try {
    const { localStorage } = document.defaultView;
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    // The choice still works for now
  }
}
