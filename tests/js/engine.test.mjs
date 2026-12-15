// Category adapters of the rendering engine.   node --test tests/js/engine.test.mjs   (Node 18+, no packages)
// Face fixtures are MediaPipe results on two real public-domain portraits (tests/js/fixtures/face_*.json, made by
// tools/make_face_fixtures.py); body fixtures are synthetic MediaPipe Pose results.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..");
const WEB = path.join(ROOT, "src", "tryon", "web", "static");
const { parseGLB } = await import(path.join(WEB, "js", "soft3d", "glb.js"));
const { renderGlasses } = await import(path.join(WEB, "js", "tryon3d.js"));
const { createAdapter, ADAPTERS } = await import(path.join(WEB, "engine", "engine.js"));
const { bakeModel } = await import(path.join(WEB, "engine", "transform.js"));
const { bodyFrame, armCapsules } = await import(path.join(WEB, "engine", "adapters", "clothing.js"));

const fixture = (n) => JSON.parse(fs.readFileSync(path.join(HERE, "fixtures", `${n}.json`), "utf8"));
const glb = (file) => { const b = fs.readFileSync(path.join(ROOT, file)); return parseGLB(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)); };
const loadModel = async (file) => glb(file);
const demo = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "demo_models", "manifest.json"), "utf8")).models;
const cfgOf = (sku) => structuredClone(demo.find((m) => m.sku === sku).tracking);
const opaque = (img) => { let n = 0; for (let i = 3; i < img.data.length; i += 4) if (img.data[i] > 40) n++; return n; };
const lowestRow = (img) => { for (let y = img.h - 1; y >= 0; y--) for (let x = 0; x < img.w; x++) if (img.data[(y * img.w + x) * 4 + 3] > 40) return img.y + y; return img.y; };
const turn = (pose, yaw) => {                                   // the same head turned by an extra yaw (degrees)
  const a = yaw * Math.PI / 180, c = Math.cos(a), s = Math.sin(a), m = pose.matrix;
  const R = [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]];
  const Ry = [c, 0, s, 0, 1, 0, -s, 0, c];
  const o = [];
  for (let r = 0; r < 3; r++) for (let k = 0; k < 3; k++) o[r * 3 + k] = R[r * 3] * Ry[k] + R[r * 3 + 1] * Ry[3 + k] + R[r * 3 + 2] * Ry[6 + k];
  return { ...pose, matrix: [o[0], o[1], o[2], m[3], o[3], o[4], o[5], m[7], o[6], o[7], o[8], m[11], 0, 0, 0, 1] };
};

test("the engine has an adapter for each of the four categories, with the right tracker", () => {
  assert.deepEqual(Object.keys(ADAPTERS).sort(), ["clothing", "earrings", "headwear", "sunglasses"]);
  assert.equal(ADAPTERS.sunglasses.tracker, "face");
  assert.equal(ADAPTERS.headwear.tracker, "face");
  assert.equal(ADAPTERS.earrings.tracker, "face");
  assert.equal(ADAPTERS.clothing.tracker, "pose");
  assert.throws(() => createAdapter("shoes", { loadModel }), /No renderer/);
});

test("transform.js applies a configuration exactly like tryon.platform.tracking.apply()", () => {
  const model = { parts: [{ positions: new Float32Array([1, 2, 3, -4, 5, 6]), normals: new Float32Array([0, 0, 1, 0, 0, 1]), indices: new Uint32Array([0, 1, 0]), material: {} }] };
  const cfg = { units: "cm", pivot: [0.01, 0.02, -0.03], rotation: [10, -20, 30], scale: 1.5, offset: [0.001, 0.002, 0.003] };
  const out = bakeModel(model, cfg).parts[0].positions;
  const want = [-0.017438672, -0.02669162, 0.086287492, -0.11216555, -0.039233121, 0.109622643];   // from the Python side
  want.forEach((v, i) => assert.ok(Math.abs(out[i] - v) < 1e-6, `component ${i}: ${out[i]} vs ${v}`));
});

test("sunglasses adapter gives exactly the original renderGlasses() result (preserved behaviour)", async () => {
  for (const name of ["face_hopper", "face_astronaut"]) {
    const f = fixture(name);
    const a = createAdapter("sunglasses", { loadModel });
    await a.load({ main: "data/demo_models/SUN-DEMO-01.glb" }, { schema: "tryon.tracking/1", category: "sunglasses", units: "m", pivot: [0, 0, 0], rotation: [0, 0, 0], scale: 1, offset: [0, 0, 0], occlusion: { head: true }, options: { tilt_deg: 4 } });
    const got = a.render({ pose: f.pose }, f.w, f.h, { ss: 1 }).layers[0];
    const want = renderGlasses(await glb("data/demo_models/SUN-DEMO-01.glb"), f.pose, f.w, f.h, { ss: 1 });
    assert.deepEqual([got.x, got.y, got.w, got.h], [want.x, want.y, want.w, want.h]);
    assert.ok(Buffer.from(got.data).equals(Buffer.from(want.data)), `${name}: pixels differ`);
  }
});

test("a cap sits on top of the head: centred on the face, above the eyes, wider than the eye distance", async () => {
  for (const name of ["face_hopper", "face_astronaut"]) {
    const f = fixture(name), P = f.points;
    const a = createAdapter("headwear", { loadModel });
    await a.load({ main: "data/demo_models/CAP-DEMO-01.glb" }, cfgOf("CAP-DEMO-01"));
    const fr = a.render({ pose: f.pose }, f.w, f.h, { ss: 1 });
    assert.equal(fr.status, "ok");
    const img = fr.layers[0];
    const eyeY = (P["33"][1] + P["263"][1]) / 2, eyeDist = Math.abs(P["263"][0] - P["33"][0]);
    const faceX = (P["234"][0] + P["454"][0]) / 2;
    assert.ok(Math.abs(img.x + img.w / 2 - faceX) < img.w * 0.12, `${name}: cap is not centred on the face`);
    assert.ok(img.y < P["10"][1], `${name}: cap top is below the hairline point`);
    assert.ok(lowestRow(img) < eyeY, `${name}: the visible cap reaches the eyes (${lowestRow(img)} vs ${eyeY})`);
    assert.ok(img.w > eyeDist * 2.2, `${name}: cap is narrower than a head (${img.w} px vs eye distance ${eyeDist})`);
  }
});

test("a cap follows the head: turning the head moves and narrows its silhouette", async () => {
  const f = fixture("face_hopper");
  const a = createAdapter("headwear", { loadModel });
  await a.load({ main: "data/demo_models/CAP-DEMO-01.glb" }, cfgOf("CAP-DEMO-01"));
  const front = a.render({ pose: f.pose }, f.w, f.h, { ss: 1 }).layers[0];
  const turned = a.render({ pose: turn(f.pose, 35) }, f.w, f.h, { ss: 1 }).layers[0];
  assert.ok(turned.x + turned.w > front.x + front.w + 15, "the brim should swing towards the image right");
  a.setAdjust({ size: 1.2, lift: 1 });
  const big = a.render({ pose: f.pose }, f.w, f.h, { ss: 1 }).layers[0];
  // the bottom edge: a raised, bigger cap can run off the top of the photo, so its top edge may be clipped at 0
  assert.ok(big.w > front.w * 1.12 && big.y + big.h < front.y + front.h - 10, "size and height sliders must work");
});

test("earrings hang below the face-oval points near each ear, one per ear, real size", async () => {
  for (const name of ["face_hopper", "face_astronaut"]) {
    const f = fixture(name), P = f.points;
    const a = createAdapter("earrings", { loadModel });
    await a.load({ pair: "data/demo_models/EAR-DEMO-01.glb" }, cfgOf("EAR-DEMO-01"));
    const fr = a.render({ pose: f.pose }, f.w, f.h, { ss: 1 });
    assert.equal(fr.status, "ok");
    assert.equal(fr.quality, "estimated");
    assert.equal(fr.layers.length, 2);
    const [L, R] = fr.layers.slice().sort((p, q) => p.x - q.x);
    const eyeDist = Math.abs(P["263"][0] - P["33"][0]);
    for (const [img, pt] of [[L, P["234"]], [R, P["454"]]]) {
      const cx = img.x + img.w / 2;
      assert.ok(Math.abs(cx - pt[0]) < eyeDist * 0.45, `${name}: earring x ${cx} far from ear-side point ${pt[0]}`);
      assert.ok(img.y > pt[1], `${name}: earring starts above the ear-side point`);
      assert.ok(img.h < eyeDist * 0.9 && img.h > eyeDist * 0.15, `${name}: a 3 cm hoop is ${img.h} px (eye distance ${eyeDist})`);
      assert.ok(opaque(img) > 20);
    }
  }
});

test("earrings: one ear only, mirrored selfies and the far ear hidden when the head turns", async () => {
  const f = fixture("face_hopper");
  const a = createAdapter("earrings", { loadModel });
  const cfg = cfgOf("EAR-DEMO-02");
  cfg.options.ears = "left";
  await a.load({ pair: "data/demo_models/EAR-DEMO-02.glb" }, cfg);
  const photo = a.render({ pose: f.pose }, f.w, f.h, { ss: 1 }).layers;
  const selfie = a.render({ pose: f.pose }, f.w, f.h, { ss: 1, mirrored: true }).layers;
  assert.equal(photo.length, 1);
  assert.ok(photo[0].x > f.w / 2, "in a normal photo the wearer's left ear is on the image right");
  assert.ok(selfie[0].x < f.w / 2, "in a mirrored selfie the wearer's left ear is on the image left");
  cfg.options.ears = "both";
  a.setConfig(cfg);
  const vis = (yaw) => a.render({ pose: turn(f.pose, yaw) }, f.w, f.h, { ss: 1 }).layers.map((l) => [l.x, opaque(l)]).sort((p, q) => p[0] - q[0]);
  const front = vis(0), away = vis(-35);
  assert.ok(front[0][1] > 50 && front[1][1] > 50, "both earrings visible from the front");
  assert.equal(away.length === 2 ? away[0][1] : 0, 0, "the image-left ear is hidden when the face turns to the image left");
  assert.ok(away[away.length - 1][1] > 50, "the near ear stays visible");
});

test("separate left/right earring models are used for their own ear", async () => {
  const f = fixture("face_hopper");
  const a = createAdapter("earrings", { loadModel });
  await a.load({ left: "data/demo_models/EAR-DEMO-01.glb", right: "data/demo_models/EAR-DEMO-02.glb" }, cfgOf("EAR-DEMO-01"));
  const layers = a.render({ pose: f.pose }, f.w, f.h, { ss: 1 }).layers.sort((p, q) => p.x - q.x);
  assert.equal(layers.length, 2);
  // wearer's left = image right in a photo -> the hoop (wider) on the right, the drop (narrow) on the left
  assert.ok(layers[1].w > layers[0].w, "left-ear model (hoop) should be on the image right");
});

// ── body ───────────────────────────────────────────────────────────────────
function body({ yaw = 0, roll = 0, mirrored = false, hips = true } = {}) {
  // 33 landmarks of a person 640x800 image, shoulders 200 px apart, torso 260 px long
  const L = Array.from({ length: 33 }, () => [0.5, 0.5, 0, 0.1]);
  const W = Array.from({ length: 33 }, () => [0, 0, 0]);
  const c = Math.cos(yaw * Math.PI / 180), s = Math.sin(yaw * Math.PI / 180);
  const r = roll * Math.PI / 180;
  const put = (i, x, y, wx, wy) => {                         // x, y pixels relative to the shoulder centre; wx, wy metres
    const X = x * Math.cos(r) - y * Math.sin(r), Y = x * Math.sin(r) + y * Math.cos(r);
    L[i] = [(320 + (mirrored ? -X : X) * (i === 0 ? 1 : 1)) / 640, (260 + Y) / 800, 0, 0.99];
    W[i] = [(mirrored ? -1 : 1) * wx * c, wy, -wx * s];
  };
  // anatomical left joints are on the image right in a normal photo
  put(11, 100 * c, 0, 0.18, -0.48); put(12, -100 * c, 0, -0.18, -0.48);
  put(13, 125, 120, 0.22, -0.25); put(14, -125, 120, -0.22, -0.25);
  put(15, 130, 230, 0.23, -0.02); put(16, -130, 230, -0.23, -0.02);
  put(17, 132, 255, 0.23, 0.0); put(18, -132, 255, -0.23, 0.0); put(19, 128, 262, 0.23, 0.01); put(20, -128, 262, -0.23, 0.01);
  if (hips) { put(23, 70 * c, 260, 0.13, 0); put(24, -70 * c, 260, -0.13, 0); }
  put(25, 72, 470, 0.13, 0.42); put(26, -72, 470, -0.13, 0.42);
  return { landmarks: L, world: W, usable: true };
}

test("body frame: shoulder width, torso length, roll and yaw from the landmarks", () => {
  const f = bodyFrame(body(), 640, 800);
  assert.ok(f.ok);
  assert.ok(Math.abs(f.widthPx - 200) < 1 && Math.abs(f.lengthPx - 260) < 1 && Math.abs(f.roll) < 0.5 && Math.abs(f.yaw) < 0.5);
  const tilted = bodyFrame(body({ roll: 10 }), 640, 800);
  assert.ok(Math.abs(tilted.roll + 10) < 1.5, `roll ${tilted.roll}`);            // image y is down: a clockwise tilt is negative
  const turned = bodyFrame(body({ yaw: 30 }), 640, 800);
  assert.ok(Math.abs(Math.abs(turned.yaw) - 30) < 2, `yaw ${turned.yaw}`);
  assert.ok(Math.abs(turned.trueWidth - 200) < 8, "the foreshortened width is corrected");
  const mirrored = bodyFrame(body({ mirrored: true }), 640, 800);
  assert.ok(mirrored.ok && Math.abs(mirrored.roll) < 0.5, "a mirrored selfie is not turned upside down");
  assert.equal(bodyFrame(body({ hips: false }), 640, 800).ok, false);
});

test("a dress covers the torso from the shoulders down, and the forearms are cut out of it", async () => {
  const a = createAdapter("clothing", { loadModel });
  await a.load({ main: "data/demo_models/DRS-DEMO-01.glb" }, cfgOf("DRS-DEMO-01"));
  const fr = a.render({ body: body() }, 640, 800, { ss: 1 });
  assert.equal(fr.status, "ok");
  const img = fr.layers[0];
  assert.ok(Math.abs(img.x + img.w / 2 - 320) < 6, "centred on the body");
  assert.ok(img.y < 260 && img.y > 180, `top of the dress at ${img.y} (shoulders at 260)`);
  assert.ok(img.y + img.h > 260 + 260 * 1.4, "a full-length dress reaches well below the hips");
  assert.ok(img.w > 200 && img.w < 420, `dress width ${img.w} for 200 px shoulders`);
  assert.ok(fr.erase.some((c) => c.kind === "forearm") && fr.erase.some((c) => c.kind === "hand"));
  const cfg = cfgOf("DRS-DEMO-01"); cfg.options.occlusion.arms = false; a.setConfig(cfg);
  assert.equal(a.render({ body: body() }, 640, 800, { ss: 1 }).erase.length, 0);
  assert.equal(a.render({ body: body({ hips: false }) }, 640, 800, { ss: 1 }).status, "unusable");
});

test("a top is stretched to the tracked torso and follows a turned body", async () => {
  const a = createAdapter("clothing", { loadModel });
  await a.load({ main: "data/demo_models/TOP-DEMO-01.glb" }, cfgOf("TOP-DEMO-01"));
  const front = a.render({ body: body() }, 640, 800, { ss: 1 }).layers[0];
  const turned = a.render({ body: body({ yaw: 30 }) }, 640, 800, { ss: 1 }).layers[0];
  assert.ok(turned.w < front.w * 0.97, "a turned torso is narrower on screen");
  a.setAdjust({ size: 1.15 });
  assert.ok(a.render({ body: body() }, 640, 800, { ss: 1 }).layers[0].w > front.w * 1.1);
});

test("arm capsules ignore landmarks the tracker is not sure about", () => {
  const b = body();
  b.landmarks[15][3] = 0.1; b.landmarks[13][3] = 0.1;          // left elbow and wrist not visible
  const caps = armCapsules(b, 640, 800, 200);
  assert.ok(caps.length >= 3 && caps.length < 6, `${caps.length} capsules`);
});

test("an adapter refuses a configuration of another category", async () => {
  const a = createAdapter("headwear", { loadModel });
  await assert.rejects(a.load({ main: "data/demo_models/CAP-DEMO-01.glb" }, cfgOf("EAR-DEMO-01")), /not 'headwear'/);
  const b = createAdapter("clothing", { loadModel });
  await assert.rejects(b.load({}, cfgOf("DRS-DEMO-01")), /no 3D model/);
});
