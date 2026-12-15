// 3.2 image try-on: a product photo with a transparent background, turned into a flat "card" model that the same
// category adapters place on the face or body as they place a 3D model (engine/adapters/*). The card lies in the x/y
// plane facing the camera (+z): x from 0 to the real width (cm, from the address), y from 0 down to -height. The
// server's tracking configuration (units "cm", pivot = the anchor point the merchant chose) puts it in place.
//
// The width travels in the address fragment ("#tryon-image=<width in cm>"), which the browser never sends to the server.
import { parseGLB } from "./soft3d/glb.js";
import { decodeImage } from "../engine/compose.js";

const FRAGMENT = /#tryon-image=([0-9.]+)/;

/** What kind of file these bytes are: "glb", "png", "webp", "jpeg" or "" (unknown). */
export function sniff(bytes) {
  const b = new Uint8Array(bytes.buffer ? bytes.buffer : bytes, bytes.byteOffset || 0, Math.min(12, bytes.byteLength));
  const s = (i, n) => String.fromCharCode(...b.slice(i, i + n));
  if (s(0, 4) === "glTF") return "glb";
  if (b[0] === 0x89 && s(1, 3) === "PNG") return "png";
  if (s(0, 4) === "RIFF" && s(8, 4) === "WEBP") return "webp";
  if (b[0] === 0xff && b[1] === 0xd8) return "jpeg";
  return "";
}

/** Width in cm carried by an image model's address, or null for a 3D model address. */
export function imageWidthCm(url) {
  const m = FRAGMENT.exec(String(url || ""));
  const v = m ? Number(m[1]) : NaN;
  return Number.isFinite(v) && v > 0 ? v : null;
}

/** The card model for a decoded image ({ width, height, data: RGBA }) widthCm wide. Same shape as parseGLB's result. */
export function cardModel(tex, widthCm) {
  const W = widthCm, H = widthCm * tex.height / tex.width;
  const material = { name: "tryon-image", base: [1, 1, 1], alpha: 1, metallic: 0, roughness: 1, blend: true, doubleSided: true,
    unlit: true, tex, emissive: [0, 0, 0] };
  const part = {
    name: "image", material, colors: null, colorStride: 0,
    positions: Float32Array.from([0, 0, 0, W, 0, 0, W, -H, 0, 0, -H, 0]),
    normals: Float32Array.from([0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1]),
    uvs: Float32Array.from([0, 0, 1, 0, 1, 1, 0, 1]),
    indices: Uint32Array.from([0, 3, 2, 0, 2, 1]),
  };
  return { parts: [part], bounds: { min: [0, -H, 0], max: [W, 0, 0] }, info: { kind: "image", width_cm: W, height_cm: H } };
}

/** A downloaded file -> a model for the renderer: a .glb as before, or an image card when the address says so. */
export async function parseAny(buf, url) {
  const kind = sniff(buf);
  const width = imageWidthCm(url);
  if (kind === "glb" || (!kind && width === null)) return parseGLB(buf, { decodeImage });
  if (width === null) throw new Error("This file is an image, but the product is not set up for image try-on.");
  const tex = await decodeImage(new Uint8Array(buf), `image/${kind || "png"}`, 1024);
  return cardModel(tex, width);
}

// ── the placement -> tracking configuration (mirror of saas/overlay.py tracking_config, for the dashboard preview) ──
const REF_WIDTH_M = { upper: 0.36, full: 0.36, lower: 0.28 };
const ANCHOR = { sunglasses: "eyes", headwear: "crown", earrings: "earlobes" };
const r6 = (x) => Math.round(x * 1e6) / 1e6;

export function cardWidthCm(category, placement) {
  if (category === "clothing") return r6(REF_WIDTH_M[placement.region] * 100 / (placement.right - placement.left));
  return placement.width_cm;
}

export function imageConfig(category, placement, widthPx, heightPx) {
  const W = cardWidthCm(category, placement), H = W * heightPx / Math.max(1, widthPx);
  const base = { schema: "tryon.tracking/1", category, units: "cm", scale: 1, offset: [0, 0, 0], occlusion: { head: false } };
  if (category === "clothing") {
    const cx = (placement.left + placement.right) / 2;
    const length = Math.min(2, Math.max(0.05, (placement.bottom - placement.top) * H / 100));
    return { ...base, anchor: placement.region === "lower" ? "hips" : "shoulders", pivot: [r6(cx * W / 100), r6(-placement.top * H / 100), 0],
      rotation: [0, 0, 0], options: { region: placement.region, reference: { width_m: REF_WIDTH_M[placement.region], length_m: r6(Math.round(length * 1e4) / 1e4) },
        fit: { width: 1, length: 1 }, occlusion: { arms: true } } };
  }
  const [u, v] = placement.anchor;
  const options = { sunglasses: { tilt_deg: 0 }, headwear: { tilt_deg: 9, head_occluder_scale: 0.97 },
    earrings: { ears: "both", hang: "gravity", face_angle_deg: 0, mirror_right: true, lobe_offset_cm: [0, 0, 0] } }[category];
  return { ...base, anchor: ANCHOR[category], pivot: [r6(u * W / 100), r6(-v * H / 100), 0], rotation: [0, 0, placement.rotate_deg || 0], options };
}
