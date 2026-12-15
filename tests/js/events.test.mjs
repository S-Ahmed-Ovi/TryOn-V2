// Widget event batching (static/widget/events.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { EventBuffer } from "../../src/tryon/web/static/widget/events.js";

test("events are sent in batches of at most 50, with the token in the body for sendBeacon", async () => {
  const sent = [];
  const buf = new EventBuffer({ url: "/x", token: "tok", every: 10_000, max: 1000, send: (body, beacon) => { sent.push([body, beacon]); return Promise.resolve(); } });
  for (let i = 0; i < 120; i++) buf.push("product_switched", `SKU-${i}`);
  buf.push("render_error", "A", "x".repeat(500));
  await buf.flush(true);
  assert.equal(sent.length, 3);
  assert.deepEqual(sent.map(([b]) => b.events.length), [50, 50, 21]);
  assert.ok(sent.every(([b, beacon]) => b.s === "tok" && beacon === true));
  assert.equal(sent[2][0].events.at(-1).detail.length, 200);
  await buf.flush();
  assert.equal(sent.length, 3);                        // nothing left
});

test("a full buffer is sent without waiting for the timer", () => {
  const sent = [];
  const buf = new EventBuffer({ url: "/x", token: "t", every: 10_000, max: 3, send: (b) => { sent.push(b); return Promise.resolve(); } });
  buf.push("a"); buf.push("b");
  assert.equal(sent.length, 0);
  buf.push("c");
  assert.equal(sent.length, 1);
  clearTimeout(buf.timer);
});
