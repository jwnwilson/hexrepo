import assert from "node:assert/strict";
import { afterEach, beforeEach, mock, test } from "node:test";

import { activate } from "../extension.js";
import { fakeHost, openPage, settle } from "./helpers.js";

const SHOWN = "/api/conversations/c1/workspace/out/a.png";
const BOTH_REQUESTS = ["GET /api/conversations/c1", "POST /api/auth/workspace-session"];

let page;
let host;
let stop;

const addImage = (src, role = "agent") =>
  page.addMessage(role, `<p><img src="${src}"></p>`).querySelector("img");

beforeEach(() => {
  host = fakeHost();
  page = openPage("/conversations/c1");
  stop = activate(host);
});
afterEach(() => {
  stop();
  mock.restoreAll();
});

test("shows an image from the workspace", async () => {
  let allow;
  host.request = (path) =>
    path.startsWith("/api/auth") ? new Promise((resolve) => (allow = resolve)) : undefined;
  const image = addImage("out/a.png");
  await settle();
  assert.equal(image.getAttribute("src"), "out/a.png");

  allow();
  await settle();

  assert.equal(image.getAttribute("src"), SHOWN);
});

test("asks for access once", async () => {
  addImage("out/a.png");
  addImage("out/b.png");
  await settle();
  addImage("out/c.png");
  await settle();

  assert.deepEqual(host.requests, BOTH_REQUESTS);
});

test("leaves web images and the user's messages alone", async () => {
  const web = addImage("https://x.test/a.png");
  const users = addImage("out/a.png", "user");
  await settle();

  assert.equal(web.getAttribute("src"), "https://x.test/a.png");
  assert.equal(users.getAttribute("src"), "out/a.png");
  assert.deepEqual(host.requests, []);
});

test("changes an image only once", async () => {
  // The whole disk as the workspace would also contain "/api"
  host.workingDir = "/";
  const image = addImage("out/a.png");
  await settle();
  await settle();

  assert.equal(image.getAttribute("src"), SHOWN);
});

test("changes an image the page has set again", async () => {
  const image = addImage("out/a.png");
  await settle();

  image.setAttribute("src", "out/a.png");
  await settle();

  assert.equal(image.getAttribute("src"), SHOWN);
});

test("does not change the next conversation's images", async () => {
  const waiting = [];
  host.request = (path) =>
    path === "/api/conversations/c1" ? new Promise((resolve) => waiting.push(resolve)) : undefined;
  addImage("out/a.png");
  await settle();

  page.goTo("/conversations/c2");
  const image = addImage("out/a.png");
  waiting.forEach((resolve) => resolve());
  await settle();

  assert.equal(image.getAttribute("src"), "/api/conversations/c2/workspace/out/a.png");
});

test("tries again after a failure, at the next message", async () => {
  mock.method(console, "error", () => {});
  host.request = () => Promise.reject(new Error("offline"));
  const image = addImage("out/a.png");
  await settle();
  page.addMessage("user", "typing");
  await settle();
  assert.equal(image.getAttribute("src"), "out/a.png");
  assert.equal(console.error.mock.callCount(), 1);

  host.request = async () => {};
  page.addMessage("agent", "More");
  await settle();

  assert.equal(image.getAttribute("src"), SHOWN);
});
