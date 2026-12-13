// 3D model previews for the dashboard (the same CPU renderer the try-on uses). Imported only by pages that show models.
import { h } from "../js/ui.js";
import { parseGLB } from "../js/soft3d/glb.js";
import { decodeImage } from "../engine/compose.js";
import { render, rotX, rotY, matMul3 } from "../js/soft3d/engine.js";

// ── 3D previews (the same CPU renderer the try-on uses) ────────────────────
const models = new Map();
export function loadGlb(url) {
  if (!models.has(url)) {
    models.set(url, fetch(url).then((r) => { if (!r.ok) throw new Error("Could not load the model."); return r.arrayBuffer(); }).then((b) => parseGLB(b, { decodeImage })).catch((e) => { models.delete(url); throw e; }));
  }
  return models.get(url);
}

export function drawModel(canvas, model, yaw = -28, pitch = 8) {
  // fit any model (any category, any unit) into the view: centre it and scale its largest side to ~14 cm at 42 cm
  const w = canvas.width, h_ = canvas.height;
  const lo = model.bounds.min, hi = model.bounds.max;
  const extent = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) || 1;
  const scale = 14 / (extent * 100);
  const R = matMul3(rotY(yaw), rotX(pitch));
  const c = [(lo[0] + hi[0]) / 2 * 100 * scale, (lo[1] + hi[1]) / 2 * 100 * scale, (lo[2] + hi[2]) / 2 * 100 * scale];
  const t = [-(R[0] * c[0] + R[1] * c[1] + R[2] * c[2]), -(R[3] * c[0] + R[4] * c[1] + R[5] * c[2]), -42 - (R[6] * c[0] + R[7] * c[1] + R[8] * c[2])];
  const img = render(model, { pose: { R, t, scale }, camera: { f: 560 * (w / 330), cx: w / 2, cy: h_ / 2, width: w, height: h_ }, ss: 2 });
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, w, h_);
  if (!img) return;
  const off = Object.assign(document.createElement("canvas"), { width: img.w, height: img.h });
  off.getContext("2d").putImageData(new ImageData(img.data, img.w, img.h), 0, 0);
  ctx.shadowColor = "rgba(14,20,17,.25)"; ctx.shadowBlur = w * 0.025; ctx.shadowOffsetY = w * 0.015;
  ctx.drawImage(off, img.x, img.y);
}

/** A canvas that draws a model when it scrolls into view. spin: slowly turn it (used in the large preview). */
export function modelCanvas(url, { width = 330, height = 190, spin = false } = {}) {
  const canvas = h("canvas", { width, height, role: "img", "aria-label": "3D model preview" });
  let started = false, raf = 0;
  const start = async () => {
    if (started) return; started = true;
    try {
      const model = await loadGlb(url);
      if (!spin) { drawModel(canvas, model); return; }
      const t0 = performance.now();
      const loop = (t) => { if (!canvas.isConnected) return; drawModel(canvas, model, -50 + 50 * Math.sin((t - t0) / 1400), 10); raf = setTimeout(() => requestAnimationFrame(loop), 40); };
      requestAnimationFrame(loop);
    } catch (err) {
      canvas.replaceWith(h("p", { class: "mute", style: { padding: "12px", textAlign: "center", fontSize: "13px" } }, err.message));
    }
  };
  if ("IntersectionObserver" in window && !spin) {
    const io = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) { io.disconnect(); start(); } }, { rootMargin: "120px" });
    queueMicrotask(() => io.observe(canvas));
  } else queueMicrotask(start);
  canvas._stop = () => clearTimeout(raf);
  return canvas;
}
