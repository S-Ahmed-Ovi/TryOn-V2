// 3.2 image try-on: a picture with a transparent background drawn as a flat card by the category adapters.
//   node --test tests/js/image.test.mjs
// fixtures/image_configs.json holds the tracking configurations the server makes (saas/overlay.py) for the default
// placements; regenerate it with tools/make_image_fixtures.py when overlay.py changes.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..", "..");
const WEB = path.join(ROOT, "src", "tryon", "web", "static");
const { createAdapter } = await import(path.join(WEB, "engine", "engine.js"));
const { cardModel, sniff, imageWidthCm } = await import(path.join(WEB, "js", "image_model.js"));

const fixture = (n) => JSON.parse(fs.readFileSync(path.join(HERE, "fixtures", `${n}.json`), "utf8"));
const CFG = fixture("image_configs");
const opaque = (img) => { let n = 0; for (let i = 3; i < img.data.length; i += 4) if (img.data[i] > 40) n++; return n; };

/** A solid picture w x h (opaque blue), with a transparent border of `border` pixels. */
function tex(w, h, border = 0) {
  const data = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const o = (y * w + x) * 4, inside = x >= border && y >= border && x < w - border && y < h - border;
    data[o] = 20; data[o + 1] = 40; data[o + 2] = 200; data[o + 3] = inside ? 255 : 0;
  }
  return { width: w, height: h, data };
}

async function adapterFor(cat) {
  const c = CFG[cat];
  const model = cardModel(tex(c.w, c.h), c.width_cm);
  const a = createAdapter(cat, { loadModel: async () => model });
  await a.load({ [cat === "earrings" ? "pair" : "main"]: "x#tryon-image=" + c.width_cm }, structuredClone(c.tracking));
  return a;
}

test("file sniffing and the width in the address fragment", () => {
  assert.equal(sniff(new TextEncoder().encode("glTF....")), "glb");
  assert.equal(sniff(Uint8Array.from([0x89, 80, 78, 71, 13, 10])), "png");
  assert.equal(sniff(new TextEncoder().encode("RIFF\0\0\0\0WEBP")), "webp");
  assert.equal(imageWidthCm("/api/v1/widget/assets/3/file?t=1&k=x#tryon-image=14.5"), 14.5);
  assert.equal(imageWidthCm("/api/v1/widget/assets/3/file?t=1&k=x"), null);
});

test("the card is as wide as the product and keeps the picture's proportions", () => {
  const m = cardModel(tex(400, 100), 14);
  assert.deepEqual(m.bounds, { min: [0, -3.5, 0], max: [14, 0, 0] });
  assert.equal(m.parts[0].material.unlit, true);
  assert.equal(m.parts[0].indices.length, 6);
});

test("image sunglasses sit across the eyes, about 14 cm wide", async () => {
  for (const name of ["face_hopper", "face_astronaut"]) {
    const f = fixture(name), P = f.points;
    const a = await adapterFor("sunglasses");
    const fr = a.render({ pose: f.pose }, f.w, f.h, { ss: 1 });
    assert.equal(fr.status, "ok");
    const img = fr.layers[0];
    const eyeX = (P["33"][0] + P["263"][0]) / 2, eyeY = (P["33"][1] + P["263"][1]) / 2, eyeDist = Math.abs(P["263"][0] - P["33"][0]);
    assert.ok(Math.abs(img.x + img.w / 2 - eyeX) < eyeDist * 0.25, `${name}: not centred between the eyes`);
    assert.ok(img.y < eyeY && img.y + img.h > eyeY, `${name}: the card does not cover the eye line`);
    assert.ok(img.w > eyeDist * 1.4 && img.w < eyeDist * 3.2, `${name}: ${img.w} px wide for eye distance ${eyeDist}`);
    assert.ok(opaque(img) > img.w * img.h * 0.5, `${name}: the picture should be drawn solid`);
    const blue = img.data.findIndex((v, i) => i % 4 === 3 && v > 250);
    assert.ok(img.data[blue - 1] > 150 && img.data[blue - 3] < 80, `${name}: unlit - the picture keeps its own colour`);
  }
});

test("an image cap stands on the head, above the eyes", async () => {
  for (const name of ["face_hopper", "face_astronaut"]) {
    const f = fixture(name), P = f.points;
    const a = await adapterFor("headwear");
    const img = a.render({ pose: f.pose }, f.w, f.h, { ss: 1 }).layers[0];
    const eyeY = (P["33"][1] + P["263"][1]) / 2, faceX = (P["234"][0] + P["454"][0]) / 2;
    assert.ok(Math.abs(img.x + img.w / 2 - faceX) < img.w * 0.15, `${name}: cap not centred on the face`);
    assert.ok(img.y + img.h < eyeY, `${name}: the cap reaches the eyes`);
    assert.ok(img.y < P["10"][1], `${name}: the cap's top is below the hairline`);
  }
});

test("one earring picture is hung on both ears (mirrored)", async () => {
  const f = fixture("face_hopper"), P = f.points;
  const a = await adapterFor("earrings");
  const layers = a.render({ pose: f.pose }, f.w, f.h, { ss: 1 }).layers.sort((p, q) => p.x - q.x);
  assert.equal(layers.length, 2);
  assert.ok(layers[0].x + layers[0].w / 2 < P["1"][0] && layers[1].x + layers[1].w / 2 > P["1"][0], "one each side of the nose");
  for (const l of layers) assert.ok(opaque(l) > 10);
});

test("an image garment spans the shoulders and follows the body", async () => {
  // the synthetic body of engine.test.mjs: shoulders 200 px apart at y = 260 of a 640 x 800 picture
  const L = Array.from({ length: 33 }, () => [0.5, 0.5, 0, 0.1]), W = Array.from({ length: 33 }, () => [0, 0, 0]);
  const put = (i, x, y) => { L[i] = [(320 + x) / 640, (260 + y) / 800, 0, 0.99]; W[i] = [x / 550, y / 550, 0]; };
  put(11, 100, 0); put(12, -100, 0); put(23, 70, 260); put(24, -70, 260); put(25, 72, 470); put(26, -72, 470);
  put(13, 160, 120); put(14, -160, 120);
  const a = await adapterFor("clothing");
  const fr = a.render({ body: { landmarks: L, world: W, usable: true } }, 640, 800, { ss: 1 });
  assert.equal(fr.status, "ok");
  const img = fr.layers[0];
  assert.ok(img.w > 200 && img.w < 380, `garment ${img.w} px for 200 px shoulders`);
  assert.ok(Math.abs(img.x + img.w / 2 - 320) < 12, "centred on the body");
  assert.ok(img.y < 260 && img.y + img.h > 470, "from above the shoulders to below the hips");
});

test("the dashboard's preview configuration is the server's configuration", async () => {
  const { imageConfig, cardWidthCm } = await import(path.join(WEB, "js", "image_model.js"));
  for (const [cat, c] of Object.entries(CFG)) {
    assert.equal(cardWidthCm(cat, c.placement), c.width_cm, cat);
    assert.deepEqual(imageConfig(cat, c.placement, c.w, c.h), c.tracking, cat);
  }
});

test("remove plain background: the border colour goes, the product stays, holes inside the product stay", async () => {
  const { removeBackground, borderColour } = await import(path.join(WEB, "js", "bgremove.js"));
  const w = 120, h = 80, data = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const o = (y * w + x) * 4, inProduct = x >= 30 && x < 90 && y >= 20 && y < 60, hole = x >= 55 && x < 65 && y >= 35 && y < 45;
    const c = inProduct && !hole ? [30, 30, 40] : [248, 247, 245];      // a dark product with a white hole on a white sheet
    data[o] = c[0] + (x % 3); data[o + 1] = c[1]; data[o + 2] = c[2]; data[o + 3] = 255;
  }
  assert.deepEqual(borderColour(data, w, h).map((v) => Math.round(v / 10)), [25, 25, 25]);
  const r = removeBackground(data, w, h, 10);
  const a = (x, y) => data[(y * w + x) * 4 + 3];
  assert.equal(a(5, 5), 0);
  assert.equal(a(40, 30), 255);
  assert.equal(a(60, 40), 255, "an enclosed area of background colour inside the product is not connected to the border");
  assert.ok(r.removed > 0.7 && r.removed < 0.8, `removed ${r.removed}`);
});
