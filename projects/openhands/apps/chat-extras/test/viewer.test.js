import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import { activate } from "../extension.js";
import { fakeHost, openPage, settle } from "./helpers.js";

const PICTURE = '<p><img src="https://x.test/a.png" alt="A chart"></p>';

let page;
let stop;

const viewer = () => document.querySelector("dialog");
const press = (target, key) =>
  target.dispatchEvent(new page.window.KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));

async function addPicture(html = PICTURE, role = "agent") {
  const image = page.addMessage(role, html).querySelector("img");
  await settle();
  return image;
}

beforeEach(() => {
  page = openPage("/conversations/c1");
  stop = activate(fakeHost());
});
afterEach(() => stop());

test("opens an image larger", async () => {
  const image = await addPicture();

  image.click();

  assert.equal(viewer().open, true);
  assert.equal(viewer().querySelector("img").src, "https://x.test/a.png");
  assert.equal(viewer().querySelector("img").alt, "A chart");
});

test("opens an image from the keyboard", async () => {
  for (const key of ["Enter", " "]) {
    const image = await addPicture();
    assert.equal(image.tabIndex, 0);
    assert.equal(image.getAttribute("role"), "button");

    press(image, key);

    assert.equal(viewer().open, true);
    viewer().close();
  }
});

test("ignores other keys", async () => {
  press(await addPicture(), "a");

  assert.equal(viewer(), null);
});

test("closes with the button or a click outside, but not on the image", async () => {
  const image = await addPicture();
  image.click();
  viewer().querySelector("img").click();
  assert.equal(viewer().open, true);

  viewer().querySelector("button").click();
  assert.equal(viewer(), null);

  image.click();
  viewer().click();
  assert.equal(viewer(), null);
});

test("leaves links, buttons and the user's images alone", async () => {
  const linked = await addPicture(`<a href="#x">${PICTURE}</a>`);
  const inButton = await addPicture(`<button>${PICTURE}</button>`);
  const users = await addPicture(PICTURE, "user");

  for (const image of [linked, inButton, users]) {
    image.click();
    assert.equal(viewer(), null);
    assert.equal(image.hasAttribute("role"), false);
  }
});

test("closes when the conversation changes or the App stops", async () => {
  (await addPicture()).click();
  assert.equal(viewer().open, true);
  page.goTo("/conversations/c2");
  await settle();
  assert.equal(viewer(), null);

  const image = await addPicture();
  image.click();
  stop();
  assert.equal(viewer(), null);
  image.click();
  assert.equal(viewer(), null);
  assert.equal(image.hasAttribute("role"), false);
});
