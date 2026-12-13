// The browser's pose code must give the server's JSON (tests/test_scale.py writes the fixture from the Python code).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { bodyJson, faceReply, headPose, rowMajor } from "../../src/tryon/web/static/engine/headpose.js";

const cases = JSON.parse(readFileSync(new URL("./fixtures/headpose_cases.json", import.meta.url)));
const close = (a, b, eps) => Math.abs(a - b) <= eps;

test("headPose matches tryon.vision.pose3d.head_pose", () => {
  assert.ok(cases.length >= 10);
  for (const c of cases) {
    const got = headPose(c.matrix, c.width, c.height);
    if (c.expected === null) { assert.equal(got, null); continue; }
    assert.deepEqual(Object.keys(got).sort(), Object.keys(c.expected).sort());
    assert.equal(got.usable, c.expected.usable);
    for (const k of ["yaw", "pitch", "roll"]) assert.ok(close(got[k], c.expected[k], 0.11), `${k} ${got[k]} vs ${c.expected[k]}`);
    assert.ok(close(got.aspect, c.expected.aspect, 1e-5));
    got.matrix.forEach((v, i) => assert.ok(close(v, c.expected.matrix[i], 1.1e-5)));
  }
});

test("a column-major matrix (MediaPipe web) is read like the server's row-major one", () => {
  const c = cases.find((x) => x.expected && x.expected.usable);
  const m = c.matrix;
  const col = [m[0], m[4], m[8], m[12], m[1], m[5], m[9], m[13], m[2], m[6], m[10], m[14], m[3], m[7], m[11], m[15]];
  assert.deepEqual(rowMajor({ rows: 4, columns: 4, data: col }), m);
  assert.deepEqual(rowMajor(m), m);
  assert.deepEqual(headPose({ data: col }, c.width, c.height), headPose(m, c.width, c.height));
});

test("replies have the server's shape", () => {
  assert.deepEqual(faceReply(3, null, 320, 240, 5), { seq: 3, ok: false, reason: "no_face" });
  assert.deepEqual(faceReply(3, [], 320, 240, 5), { seq: 3, ok: false, reason: "unusable" });
  const c = cases.find((x) => x.expected && x.expected.usable);
  const r = faceReply(9, c.matrix, c.width, c.height, 12.345);
  assert.equal(r.ok, true); assert.equal(r.seq, 9); assert.equal(r.ms, 12.3); assert.equal(r.pose.matrix.length, 16);
});

test("bodyJson gives the same verdicts as body.body_json", () => {
  const pts = Array.from({ length: 33 }, (_, i) => ({ x: 0.5 + i * 0.001, y: 0.3 + i * 0.01, z: -0.1, visibility: 0.9 }));
  pts[11] = { x: 0.6, y: 0.4, z: 0, visibility: 0.9 }; pts[12] = { x: 0.4, y: 0.4, z: 0, visibility: 0.9 };
  assert.equal(bodyJson(pts, pts).usable, true);
  assert.equal(bodyJson(pts.slice(0, 20), null).reason, "Step back so your whole upper body is visible.");
  const hidden = pts.map((p, i) => (i === 23 ? { ...p, visibility: 0.1 } : p));
  assert.equal(bodyJson(hidden, null).reason, "Step back so your hips are in view too.");
});
