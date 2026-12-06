// Dresses and clothing from MediaPipe Pose Landmarker (33 body landmarks, image + world coordinates).
//
// WHAT THIS IS: a fitted 3D overlay. The garment model is placed on the shoulder (or hip) midpoint, turned with the torso
// (roll from the shoulder line and torso axis, yaw from the depth of the two shoulders), scaled to the tracked shoulder (or
// hip) width and stretched to the tracked torso (or leg) length. Forearms, hands and - optionally - upper arms that are in
// front of the garment are cut out of it, using capsules around the tracked arm landmarks.
// WHAT THIS IS NOT: cloth simulation, body-shape estimation or per-limb skinning. Sleeves stay where the model has them.
//
// Garment models: metres after the configuration is applied; pivot on the shoulder-joint midpoint (upper / full) or the
// hip-joint midpoint (lower); +x towards the image right, +y up, +z towards the camera. options.reference holds the model's
// own joint width and length, options.fit scales the result.
import { render } from "../../js/soft3d/engine.js";
import { BaseAdapter, nothing } from "../adapter.js";
import { bakeModel, mul3, rotY, rotZ, diag3 } from "../transform.js";

export const LM = { SHOULDER_L: 11, SHOULDER_R: 12, ELBOW_L: 13, ELBOW_R: 14, WRIST_L: 15, WRIST_R: 16, PINKY_L: 17, PINKY_R: 18,
  INDEX_L: 19, INDEX_R: 20, HIP_L: 23, HIP_R: 24, KNEE_L: 25, KNEE_R: 26 };
const DEPTH_CM = 250;               // virtual distance of the body plane (weak perspective)
const MIN_VIS = 0.5;
const MAX_YAW = 50;

class OneEuro {
  constructor(minCutoff = 1.2, beta = 0.25) { this.min = minCutoff; this.beta = beta; this.x = null; this.dx = 0; this.t = 0; }
  static a(c, dt) { const tau = 1 / (2 * Math.PI * c); return 1 / (1 + tau / dt); }
  reset() { this.x = null; }
  filter(v, t) {
    if (this.x === null) { this.x = v; this.dx = 0; this.t = t; return v; }
    const dt = Math.max(1e-3, t - this.t); this.t = t;
    this.dx += OneEuro.a(1, dt) * ((v - this.x) / dt - this.dx);
    this.x += OneEuro.a(this.min + this.beta * Math.abs(this.dx), dt) * (v - this.x);
    return this.x;
  }
}

export class LandmarkSmoother {
  constructor() { this.f = new Map(); }
  reset() { this.f.clear(); }
  update(list, t) {
    return list.map((p, i) => p.map((v, k) => {
      if (k === 3) return v;                                         // visibility is not smoothed
      const key = i * 4 + k;
      if (!this.f.has(key)) this.f.set(key, new OneEuro());
      return this.f.get(key).filter(v, t);
    }));
  }
}

const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const deg = (r) => r * 180 / Math.PI;

/**
 * The body measurements the garment needs, in pixels of a width x height image. Points are ordered by IMAGE side
 * ("a" = the one further to the image right), so a mirrored selfie and a normal photo are handled the same way.
 */
export function bodyFrame(body, width, height, region = "upper") {
  const L = body.landmarks, W = body.world || null;
  const px = (i) => [L[i][0] * width, L[i][1] * height];
  const vis = (i) => (L[i][3] ?? 1) >= MIN_VIS;
  const pair = (l, r) => (L[l][0] >= L[r][0] ? [l, r] : [r, l]);
  const [sa, sb] = pair(LM.SHOULDER_L, LM.SHOULDER_R);
  const [ha, hb] = pair(LM.HIP_L, LM.HIP_R);
  const [ka, kb] = pair(LM.KNEE_L, LM.KNEE_R);
  const lower = region === "lower";
  const topIdx = lower ? [ha, hb] : [sa, sb];
  const botIdx = lower ? [ka, kb] : [ha, hb];
  const need = [...topIdx, ...botIdx];
  if (!need.every(vis)) {
    return { ok: false, reason: lower ? "Step back so your hips and knees are visible." : "Step back so your shoulders and hips are visible." };
  }
  const A = px(topIdx[0]), B = px(topIdx[1]);
  const top = mid(A, B), bottom = mid(px(botIdx[0]), px(botIdx[1]));
  const widthPx = dist(A, B), lengthPx = dist(top, bottom);
  // yaw from the depth difference of the two top joints (world metres; MediaPipe: smaller z = closer to the camera)
  let yaw = 0;
  if (W) {
    const wa = W[topIdx[0]], wb = W[topIdx[1]];
    yaw = deg(Math.atan2(wa[2] - wb[2], Math.abs(wa[0] - wb[0]) || 1e-6));
  }
  yaw = Math.max(-MAX_YAW, Math.min(MAX_YAW, yaw));
  // roll: average of the shoulder line and the torso axis (image y points down)
  const lineRoll = deg(Math.atan2(-(A[1] - B[1]), A[0] - B[0]));
  const axisRoll = deg(Math.atan2(-(top[1] - bottom[1]), top[0] - bottom[0])) - 90;
  const roll = (lineRoll + axisRoll) / 2;
  const trueWidth = widthPx / Math.max(Math.cos(yaw * Math.PI / 180), 0.45);
  if (widthPx < 0.04 * width) return { ok: false, reason: "Come a little closer to the camera." };
  return { ok: true, top, bottom, widthPx, trueWidth, lengthPx, yaw, roll };
}

/** Capsules (in pixels) around arm parts that should appear in front of the garment. */
export function armCapsules(body, width, height, shoulderWidthPx, { upperArms = true } = {}) {
  const L = body.landmarks;
  const px = (i) => [L[i][0] * width, L[i][1] * height];
  const ok = (...ids) => ids.every((i) => (L[i][3] ?? 1) >= MIN_VIS);
  const caps = [];
  for (const [s, e, w, p, x] of [[LM.SHOULDER_L, LM.ELBOW_L, LM.WRIST_L, LM.PINKY_L, LM.INDEX_L], [LM.SHOULDER_R, LM.ELBOW_R, LM.WRIST_R, LM.PINKY_R, LM.INDEX_R]]) {
    if (upperArms && ok(s, e)) caps.push({ a: px(s), b: px(e), r: 0.13 * shoulderWidthPx, kind: "upper_arm" });
    if (ok(e, w)) caps.push({ a: px(e), b: px(w), r: 0.10 * shoulderWidthPx, kind: "forearm" });
    if (ok(w)) {
      const tip = ok(p, x) ? mid(px(p), px(x)) : px(w);
      caps.push({ a: px(w), b: tip, r: 0.11 * shoulderWidthPx, kind: "hand" });
    }
  }
  return caps;
}

export class ClothingAdapter extends BaseAdapter {
  static id = "clothing";
  static tracker = "pose";

  constructor(opts) { super(opts); this.smoother = new LandmarkSmoother(); this.model = null; }

  bake() {
    const src = this.sources.main || Object.values(this.sources)[0];
    this.model = src ? bakeModel(src, this.config) : null;
  }

  reset() { this.smoother.reset(); }

  placement(body, width, height) {
    const o = this.config.options || {};
    const region = o.region || "upper";
    const fr = bodyFrame(body, width, height, region);
    if (!fr.ok) return fr;
    const ref = o.reference || { width_m: 0.36, length_m: 0.48 };
    const fit = o.fit || { width: 1, length: 1 };
    const a = this.adjust;
    const f = height;                                   // virtual camera: focal length = image height (~53 degree fov)
    const pxPerCm = f / DEPTH_CM;
    const S = (fr.trueWidth * fit.width * (a.size ?? 1)) / (ref.width_m * 100 * pxPerCm);
    const sy = Math.max(0.7, Math.min(1.45, (fr.lengthPx * fit.length) / (ref.length_m * 100 * S * pxPerCm)));
    const R = mul3(rotZ(fr.roll), mul3(rotY(fr.yaw), diag3(1, sy, 1)));
    const lift = (a.lift ?? 0) * fr.widthPx * 0.25;      // the height slider moves by a quarter shoulder width per unit
    const tx = fr.top[0], ty = fr.top[1] - lift;
    const t = [(tx - width / 2) * DEPTH_CM / f, -(ty - height / 2) * DEPTH_CM / f, -DEPTH_CM];
    return { ok: true, frame: fr, pose: { R, t, scale: S }, camera: { f, cx: width / 2, cy: height / 2, width, height } };
  }

  render(tracking, width, height, opts = {}) {
    const raw = tracking && tracking.body;
    if (!raw || !this.model) return nothing("no_target");
    if (raw.usable === false) return nothing("unusable", raw.reason || "Step back so your upper body is visible.");
    const body = opts.smooth && opts.now != null ? { ...raw, landmarks: this.smoother.update(raw.landmarks, opts.now / 1000) } : raw;
    const pl = this.placement(body, width, height);
    if (!pl.ok) return nothing("unusable", pl.reason);
    const img = render(this.model, { pose: pl.pose, camera: pl.camera, ss: opts.ss ?? 1, exposure: opts.exposure ?? 1 });
    const o = this.config.options || {};
    const erase = o.occlusion?.arms === false ? [] : armCapsules(body, width, height, pl.frame.widthPx);
    return { status: "ok", layers: img ? [img] : [], erase, quality: "estimated", frame: pl.frame };
  }
}
