// Render the landing page's studio shots: the display bust (tools/make_bust.py) wearing real products, each product
// placed by its own category adapter exactly as in the widget. Writes RGBA layers; tools/render_landing.py composes them.
//   node tools/render_landing.mjs <scene.json> <out-dir>
// scene.json: { w, h, yaw, pitch, dist, fov, lift, items: [{ category, file, tracking }] }
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { png } from "./engine_render.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const WEB = path.join(ROOT, "src", "tryon", "web", "static");
const { parseGLB } = await import(path.join(WEB, "js", "soft3d", "glb.js"));
const { render } = await import(path.join(WEB, "js", "soft3d", "engine.js"));
const { createAdapter } = await import(path.join(WEB, "engine", "engine.js"));
const { cameraFor } = await import(path.join(WEB, "engine", "face.js"));
const { facePose, referenceBody } = await import(path.join(WEB, "engine", "preview.js"));
const { bakeModel } = await import(path.join(WEB, "engine", "transform.js"));

const load = (file) => { const b = fs.readFileSync(path.resolve(ROOT, file)); return parseGLB(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)); };

const [sceneFile, outDir] = process.argv.slice(2);
const S = JSON.parse(fs.readFileSync(sceneFile, "utf8"));
fs.mkdirSync(outDir, { recursive: true });
const { w: W, h: H } = S;
const pose = facePose(S.yaw, S.pitch, S.dist);
pose.fov_y = S.fov;
pose.matrix[7] += S.lift || 0;                         // move the head up or down in the frame (cm)
pose.matrix[3] += S.shift || 0;                        // and sideways
const m = pose.matrix;
const R = [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]], t = [m[3], m[7], m[11]];
const camera = cameraFor(W, H, S.fov);
const project = (p) => {
  const X = R[0] * p[0] + R[1] * p[1] + R[2] * p[2] + t[0], Y = R[3] * p[0] + R[4] * p[1] + R[5] * p[2] + t[1], Z = R[6] * p[0] + R[7] * p[1] + R[8] * p[2] + t[2];
  return [camera.cx + camera.f * X / -Z, camera.cy - camera.f * Y / -Z];
};

// a pose-landmarker result that matches the bust: shoulder joints and hips projected from the bust's own frame
function bustBody() {
  const body = referenceBody(W, H, S.yaw);
  const put = (i, p) => { const [x, y] = project(p); body.landmarks[i] = [x / W, y / H, 0, 0.99]; };
  put(0, [0, -1, 7.4]);
  put(11, [14.2, -18.0, -3.8]); put(12, [-14.2, -18.0, -3.8]);         // shoulder joints, inside the shoulder caps
  put(23, [11.5, -76, -3.0]); put(24, [-11.5, -76, -3.0]);             // hips, below the frame
  for (const i of [13, 14, 15, 16, 17, 18, 19, 20]) body.landmarks[i][3] = 0;   // a bust has no arms
  return body;
}

const layers = [];
function save(name, img) {
  if (!img) return;
  const file = path.join(outDir, `${name}.png`);
  fs.writeFileSync(file, png(img.w, img.h, img.data));
  layers.push({ name, x: img.x, y: img.y, w: img.w, h: img.h, file });
}

// a dress form (tools/make_bust.py) instead of the bust: a body result standing in the frame, and the form placed with
// the very pose the clothing adapter computes for the garment, so the dress hangs on it exactly as the adapter fits it
async function formBody() {
  const F = S.form, body = referenceBody(W, H, S.yaw || 0);
  const sw = F.shoulder_px, top = F.top_px, len = sw * 48 / 36, cx = W / 2;
  const c = Math.cos((S.yaw || 0) * Math.PI / 180);
  const put = (i, x, y, v = 0.99) => { body.landmarks[i] = [x / W, y / H, 0, v]; };
  put(11, cx + sw / 2 * c, top); put(12, cx - sw / 2 * c, top);
  put(23, cx + sw * 0.32 * c, top + len); put(24, cx - sw * 0.32 * c, top + len);
  put(25, cx + sw * 0.33 * c, top + len * 1.9); put(26, cx - sw * 0.33 * c, top + len * 1.9);
  for (const i of [13, 14, 15, 16, 17, 18, 19, 20]) body.landmarks[i][3] = 0;
  return body;
}
if (S.form) {
  const body = await formBody();
  const dress = S.items[0];
  const a = createAdapter("clothing", { loadModel: async (f) => load(f) });
  await a.load({ main: dress.file }, dress.tracking);
  const pl = a.placement(body, W, H);
  const form = bakeModel(await load("src/tryon/web/static/saas/landing/dressform.glb"), dress.tracking);
  save("form", render(form, { pose: pl.pose, camera: pl.camera, ss: S.ss || 3 }));
  const frame = a.render({ body }, W, H, { ss: S.ss || 3 });
  (frame.layers || []).forEach((l, k) => save(`0-clothing-${k}`, l));
  fs.writeFileSync(path.join(outDir, "layers.json"), JSON.stringify({ w: W, h: H, layers }, null, 1));
  console.log(layers.map((l) => l.name).join(" "));
  process.exit(0);
}

const bust = await load("src/tryon/web/static/saas/landing/bust.glb");
for (const p of bust.parts) p.material = { ...p.material, base: S.skin || p.material.base, roughness: S.roughness ?? p.material.roughness };
save("bust", render(bust, { pose: { R, t, scale: 1 }, camera, unit: 1, ss: S.ss || 3, exposure: S.exposure || 1 }));

for (const [i, it] of (S.items || []).entries()) {
  const a = createAdapter(it.category, { loadModel: async (f) => load(f) });
  await a.load(it.category === "earrings" ? { pair: it.file } : { main: it.file }, it.tracking);
  const tracking = it.category === "clothing" ? { body: bustBody() } : { pose };
  const frame = a.render(tracking, W, H, { ss: S.ss || 3 });
  if (frame.status !== "ok" && frame.status !== undefined && !frame.layers?.length) console.error(it.category, frame.status, frame.message);
  (frame.layers || []).forEach((l, k) => save(`${i}-${it.category}-${k}`, l));
}
const points = Object.fromEntries(Object.entries(S.points || {}).map(([k, p]) => [k, project(p).map((v, i) => +(v / (i ? H : W)).toFixed(4))]));
fs.writeFileSync(path.join(outDir, "layers.json"), JSON.stringify({ w: W, h: H, layers, points }, null, 1));
console.log(layers.map((l) => l.name).join(" "), JSON.stringify(points));
