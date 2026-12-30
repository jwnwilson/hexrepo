import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { activate } from "../extension.js";
import { fakeHost, openPage, settle } from "./helpers.js";

const LOG_OUT = 'a[aria-label="Log out"]';
let stop;
afterEach(() => stop?.());

/** One gear is in the open sidebar and the phone's menu, the other in the narrow sidebar. */
const addGear = (name) => {
  const row = document.createElement("div");
  row.innerHTML = `<a data-testid="${name}" href="/canvas/settings"></a>`;
  document.body.append(row);
  return row;
};

test("offers Log out beside every settings link, once each", async () => {
  openPage("/canvas/conversations");
  const open = addGear("backend-selector-settings-link");
  stop = activate(fakeHost());
  // The sidebar draws itself again when it is folded
  const narrow = addGear("collapsed-settings-link");
  await settle();

  for (const row of [open, narrow]) {
    const [link, ...others] = row.querySelectorAll(LOG_OUT);
    assert.equal(others.length, 0);
    assert.equal(link.getAttribute("href"), "/oauth2/sign_out");
    assert.equal(link.previousElementSibling, row.firstElementChild);
  }
});

test("keeps one Log out when OpenHands swaps the settings link", async () => {
  openPage();
  const row = addGear("backend-selector-settings-link");
  stop = activate(fakeHost());

  // As React does it: the new one goes to the end of the row
  const next = row.firstElementChild.cloneNode();
  row.firstElementChild.remove();
  row.append(next);
  await settle();

  assert.equal(row.querySelectorAll(LOG_OUT).length, 1);
});

test("takes Log out away with the App", () => {
  openPage();
  addGear("backend-selector-settings-link");

  activate(fakeHost())();

  assert.equal(document.querySelector(LOG_OUT), null);
});
