// A reference head and a reference body for previewing placement without a camera (dashboard "Try-on configuration").
// The head is MediaPipe's own canonical face mesh plus the same head shape the hat adapter uses, so what the merchant sees
// here is placed exactly like it will be on a tracked face. The body is a synthetic MediaPipe Pose result.
import { CANONICAL_FACE } from "./reference_head.js";
import { FACE_GEOMETRY } from "./face.js";

function normals(pos, idx) {
  const n = new Float32Array(pos.length);
  for (let t = 0; t < idx.length; t += 3) {
    const a = idx[t] * 3, b = idx[t + 1] * 3, c = idx[t + 2] * 3;
    const ux = pos[b] - pos[a], uy = pos[b + 1] - pos[a + 1], uz = pos[b + 2] - pos[a + 2];
    const vx = pos[c] - pos[a], vy = pos[c + 1] - pos[a + 1], vz = pos[c + 2] - pos[a + 2];
    const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    for (const i of [a, b, c]) { n[i] += nx; n[i + 1] += ny; n[i + 2] += nz; }
  }
  for (let i = 0; i < n.length; i += 3) { const l = Math.hypot(n[i], n[i + 1], n[i + 2]) || 1; n[i] /= l; n[i + 1] /= l; n[i + 2] /= l; }
  return n;
}

const SKIN = { name: "head", base: [0.78, 0.74, 0.70], alpha: 1, metallic: 0, roughness: 0.8, blend: false, doubleSided: true, tex: null, emissive: [0, 0, 0] };

function ellipsoid({ center, radii }, nu = 28, nv = 40) {
  const P = [], I = [];
  for (let i = 0; i <= nu; i++) {
    const a = -Math.PI / 2 + (Math.PI * i) / nu;
    for (let j = 0; j < nv; j++) {
      const t = (2 * Math.PI * j) / nv;
      P.push(center[0] + radii[0] * Math.cos(a) * Math.sin(t), center[1] + radii[1] * Math.sin(a), center[2] + radii[2] * Math.cos(a) * Math.cos(t));
    }
  }
  for (let i = 0; i < nu; i++) for (let j = 0; j < nv; j++) {
    const a = i * nv + j, b = (i + 1) * nv + j, c = (i + 1) * nv + ((j + 1) % nv), d = i * nv + ((j + 1) % nv);
    I.push(a, b, c, a, c, d);
  }
  return { positions: Float32Array.from(P), indices: Uint32Array.from(I) };
}

/** The reference head as a renderable model, in canonical centimetres (render it with unit: 1). */
export function referenceHead() {
  const face = { positions: Float32Array.from(CANONICAL_FACE.positions), indices: Uint32Array.from(CANONICAL_FACE.indices) };
  const skull = ellipsoid({ center: FACE_GEOMETRY.fullHead.center, radii: FACE_GEOMETRY.fullHead.radii.map((r, k) => r * [0.9, 0.84, 0.88][k]) });
  const neck = ellipsoid({ center: [0, -11, -6.5], radii: [5.2, 8, 5.2] }, 12, 24);
  return { parts: [face, skull, neck].map((m, i) => ({ name: ["face", "skull", "neck"][i], positions: m.positions, normals: normals(m.positions, m.indices),
    indices: m.indices, colors: null, colorStride: 0, uvs: null, material: { ...SKIN } })), bounds: null, info: {} };
}

/** A head pose like the server sends (row-major 4x4, canonical head -> camera), yaw/pitch in degrees. */
export function facePose(yaw = 0, pitch = 0, dist = 50) {
  const y = yaw * Math.PI / 180, p = pitch * Math.PI / 180;
  const cy = Math.cos(y), sy = Math.sin(y), cp = Math.cos(p), sp = Math.sin(p);
  // R = Ry(yaw) * Rx(-pitch): positive pitch = looking up
  const R = [cy, 0, sy, 0, 1, 0, -sy, 0, cy];
  const Rx = [1, 0, 0, 0, cp, sp, 0, -sp, cp];
  const M = new Array(9);
  for (let r = 0; r < 3; r++) for (let c = 0; c < 3; c++) M[r * 3 + c] = R[r * 3] * Rx[c] + R[r * 3 + 1] * Rx[3 + c] + R[r * 3 + 2] * Rx[6 + c];
  return { matrix: [M[0], M[1], M[2], 0, M[3], M[4], M[5], -1.5, M[6], M[7], M[8], -dist, 0, 0, 0, 1], fov_y: 63, yaw, pitch, roll: 0, usable: true };
}

/** A synthetic MediaPipe Pose result: a person facing the camera in a width x height image, turned by `yaw` degrees. */
export function referenceBody(width, height, yaw = 0) {
  const L = Array.from({ length: 33 }, () => [0.5, 0.5, 0, 0.2]);
  const W = Array.from({ length: 33 }, () => [0, 0, 0]);
  const c = Math.cos(yaw * Math.PI / 180), s = Math.sin(yaw * Math.PI / 180);
  const u = height / 800, cx = width / 2, top = height * 0.27;
  const put = (i, x, y, wx, wy) => { L[i] = [(cx + x * u) / width, (top + y * u) / height, 0, 0.99]; W[i] = [wx * c, wy, -wx * s]; };
  put(0, 0, -120, 0, -0.68);                                           // nose
  put(11, 105 * c, 0, 0.18, -0.48); put(12, -105 * c, 0, -0.18, -0.48);
  put(13, 135 * c + 8, 140, 0.21, -0.24); put(14, -135 * c - 8, 140, -0.21, -0.24);
  put(15, 150 * c + 10, 265, 0.22, -0.02); put(16, -150 * c - 10, 265, -0.22, -0.02);
  put(17, 152 * c + 10, 290, 0.22, 0.01); put(18, -152 * c - 10, 290, -0.22, 0.01);
  put(19, 146 * c + 10, 298, 0.22, 0.02); put(20, -146 * c - 10, 298, -0.22, 0.02);
  put(23, 72 * c, 280, 0.13, 0); put(24, -72 * c, 280, -0.13, 0);
  put(25, 76 * c, 500, 0.13, 0.42); put(26, -76 * c, 500, -0.13, 0.42);
  put(27, 78 * c, 700, 0.13, 0.82); put(28, -78 * c, 700, -0.13, 0.82);
  return { landmarks: L, world: W, usable: true };
}

/** Draw a neutral mannequin for the reference body on a 2D canvas context. */
export function drawMannequin(ctx, body, width, height) {
  const P = (i) => [body.landmarks[i][0] * width, body.landmarks[i][1] * height];
  const sw = Math.hypot(P(11)[0] - P(12)[0], P(11)[1] - P(12)[1]);
  ctx.save();
  ctx.fillStyle = "#d9d2c9"; ctx.strokeStyle = "#d9d2c9"; ctx.lineCap = "round"; ctx.lineJoin = "round";
  const limb = (a, b, r) => { ctx.lineWidth = r * 2; ctx.beginPath(); ctx.moveTo(...P(a)); ctx.lineTo(...P(b)); ctx.stroke(); };
  limb(23, 25, sw * 0.16); limb(24, 26, sw * 0.16); limb(25, 27, sw * 0.12); limb(26, 28, sw * 0.12);
  ctx.beginPath();
  const [l, r, hl, hr] = [P(11), P(12), P(23), P(24)];
  ctx.moveTo(l[0] + sw * 0.08, l[1] - sw * 0.04); ctx.lineTo(r[0] - sw * 0.08, r[1] - sw * 0.04);
  ctx.lineTo(hr[0] - sw * 0.12, hr[1] + sw * 0.08); ctx.lineTo(hl[0] + sw * 0.12, hl[1] + sw * 0.08); ctx.closePath(); ctx.fill();
  limb(11, 13, sw * 0.12); limb(12, 14, sw * 0.12); limb(13, 15, sw * 0.095); limb(14, 16, sw * 0.095);
  const n = P(0);
  ctx.beginPath(); ctx.ellipse(n[0], n[1] - sw * 0.05, sw * 0.27, sw * 0.34, 0, 0, Math.PI * 2); ctx.fill();
  limb(11, 12, sw * 0.06);
  ctx.lineWidth = sw * 0.22; ctx.beginPath(); ctx.moveTo(n[0], n[1] + sw * 0.2); ctx.lineTo((l[0] + r[0]) / 2, l[1]); ctx.stroke();
  ctx.restore();
}
