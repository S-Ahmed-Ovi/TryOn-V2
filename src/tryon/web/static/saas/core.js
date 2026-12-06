// Shared helpers for the dashboard: API client, formatting, copy buttons, 3D model previews.
import { h, toast } from "../js/ui.js";
import { parseGLB } from "../js/soft3d/glb.js";
import { decodeImage } from "../engine/compose.js";
import { render, rotX, rotY, matMul3 } from "../js/soft3d/engine.js";

export { h, toast };

// ── session ────────────────────────────────────────────────────────────────
export const session = {
  get token() { try { return localStorage.getItem("tryon_token"); } catch { return null; } },
  set token(v) { try { v ? localStorage.setItem("tryon_token", v) : localStorage.removeItem("tryon_token"); } catch { /* storage blocked */ } },
  me: null,
};

export async function api(path, { method = "GET", json, form } = {}) {
  const headers = {};
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  let body;
  if (json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(json); }
  if (form) body = form;
  let res;
  try { res = await fetch(`/api/v1${path}`, { method, headers, body }); }
  catch { throw new Error("Cannot reach the TryOn server. Is it still running?"); }
  let data = null;
  try { data = await res.json(); } catch { /* empty */ }
  if (res.status === 401 && session.token && !path.startsWith("/auth/")) {
    session.token = null; session.me = null;
    location.hash = "#/login";
    throw new Error("Your session has ended. Sign in again.");
  }
  if (!res.ok) {
    let msg = data && data.detail;
    if (Array.isArray(msg)) msg = msg.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
    throw Object.assign(new Error(msg || `Something went wrong (${res.status}).`), { status: res.status });
  }
  return data;
}

export const withToken = (url) => `${url}${url.includes("?") ? "&" : "?"}t=${encodeURIComponent(session.token || "")}`;

// ── formatting ─────────────────────────────────────────────────────────────
export const money = (v, cur = "USD") => (v == null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: cur }).format(v));
export function ago(iso) {
  if (!iso) return "never";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
export const bytes = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

export function copyBox(text, { multiline = false } = {}) {
  const btn = h("button", { type: "button", onclick: async () => {
    try { await navigator.clipboard.writeText(text); } catch {
      const ta = h("textarea", { style: { position: "fixed", opacity: "0" } }); ta.value = text; document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove();
    }
    btn.textContent = "Copied"; setTimeout(() => (btn.textContent = "Copy"), 1400);
  } }, "Copy");
  return h("div", { class: "copy" }, multiline ? h("pre", {}, text) : h("code", {}, text), btn);
}

export function chip(text, kind = "") { return h("span", { class: `chip ${kind}` }, h("i"), text); }

export async function busy(button, fn) {
  const label = [...button.childNodes];
  button.disabled = true;
  button.replaceChildren(h("span", { class: "spin" }), "Working…");
  try { return await fn(); }
  finally { button.disabled = false; button.replaceChildren(...label); }
}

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
