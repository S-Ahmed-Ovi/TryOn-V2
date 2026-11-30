// TryOn hosted widget: runs inside the iframe the SDK opens on a retailer's website.
// It reuses the existing try-on engine (photo -> head pose on the server -> 3D glasses drawn on the CPU in the browser).
import { LiveTryOn } from "../js/live3d.js";
import { loadModel, preloadModel } from "../js/models.js";
import { prepareFile } from "../js/photo.js";
import { TryOnStage } from "../js/stage.js";
import { $, h, toast } from "../js/ui.js";

const params = new URLSearchParams(location.search);
const token = params.get("s") || "";
const BLANK = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";   // the 3D view does not need the flat picture
const FACE_CM = 14.4;

const S = { boot: null, selected: null, ranking: new Map(), photo: null, face: null, live: false, view: "loading" };
let hostOrigin = "";
try { hostOrigin = JSON.parse(atob(token.split(".")[0].replace(/-/g, "+").replace(/_/g, "/"))).org || ""; } catch { /* invalid token: handled by the server */ }

// ── talking to the SDK on the retailer's page ─────────────────────────────
function toHost(message) {
  if (window.parent === window || !hostOrigin) return;
  window.parent.postMessage({ ns: "tryon-widget", v: 1, ...message }, hostOrigin);     // only ever to the origin this session was opened for
}
window.addEventListener("message", (ev) => {
  if (ev.origin !== hostOrigin || ev.source !== window.parent) return;
  const d = ev.data;
  if (!d || d.ns !== "tryon-sdk" || d.v !== 1) return;                                     // init is the only message; nothing to do with it yet
});

// ── API ────────────────────────────────────────────────────────────────────
async function call(path, options = {}) {
  let res;
  try { res = await fetch(path, { ...options, headers: { Authorization: `Bearer ${token}`, ...(options.headers || {}) } }); }
  catch { throw new Error("We can't reach TryOn. Check your connection and try again."); }
  let body = null;
  try { body = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) throw Object.assign(new Error((body && typeof body.detail === "string" && body.detail) || `TryOn had a problem (${res.status}).`), { status: res.status });
  return body;
}
const track = (type, sku) => call("/api/v1/widget/event", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ type, sku: sku || S.selected }) }).catch(() => {});

// ── theme ──────────────────────────────────────────────────────────────────
const lum = (hex) => { const n = parseInt(hex.slice(1), 16); const c = [n >> 16, (n >> 8) & 255, n & 255].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
function applyTheme(cfg, tenant) {
  const root = document.documentElement;
  root.dataset.theme = cfg.theme === "dark" ? "dark" : "light";
  root.style.setProperty("--brand", cfg.primary_color);
  root.style.setProperty("--on-brand", lum(cfg.primary_color) > 0.45 ? "#111111" : "#ffffff");
  const accent = cfg.theme === "dark" && lum(cfg.primary_color) < 0.3 ? `color-mix(in srgb, ${cfg.primary_color} 40%, white)` : cfg.primary_color;
  root.style.setProperty("--accent", accent);
  root.style.setProperty("--on-accent", cfg.theme === "dark" && lum(cfg.primary_color) < 0.3 ? "#111111" : lum(cfg.primary_color) > 0.45 ? "#111111" : "#ffffff");
  if (cfg.theme !== "dark") root.style.setProperty("--bg", cfg.secondary_color);
  root.style.setProperty("--r", { sharp: "4px", soft: "12px", round: "22px" }[cfg.radius] || "12px");
  const brand = $("#brand");
  brand.replaceChildren();
  if (cfg.logo_url) brand.append(h("img", { src: cfg.logo_url, alt: tenant.name, onerror: (e) => e.target.replaceWith(h("span", { class: "wordmark" }, tenant.name)) }));
  else brand.append(h("span", { class: "wordmark" }, tenant.name));
  document.title = `Virtual try-on · ${tenant.name}`;
}

// ── views ──────────────────────────────────────────────────────────────────
function setView(view) {
  S.view = view;
  $("#stage").dataset.view = view;
  $("#toolbar").hidden = !(view === "result" || view === "live");
  $("#btn-live2").hidden = !(S.boot && S.boot.live_camera && liveOk() && view === "result");
}
const liveOk = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia) && window.isSecureContext;
function fail(title, text, closeLabel = "Close") {
  $("#err-title").textContent = title;
  $("#err-text").textContent = text;
  $("#btn-err").textContent = closeLabel;
  setView("error");
}
const product = (sku) => S.boot.products.find((p) => p.sku === sku);
const money = (p) => (p.price == null ? "" : new Intl.NumberFormat("en-US", { style: "currency", currency: p.currency || "USD" }).format(p.price));

// ── selected product & list ────────────────────────────────────────────────
function renderSelected() {
  const p = product(S.selected);
  const box = $("#selected");
  box.replaceChildren(
    p.image_url ? h("img", { src: p.image_url, alt: "" }) : null,
    h("div", {}, h("h2", {}, p.name), p.price != null ? h("p", { class: "price" }, money(p)) : null,
      h("button", { class: "view-product", type: "button", onclick: () => toHost({ type: "navigate", sku: p.sku }) }, "View product")));
}
function renderList() {
  const ul = $("#list");
  ul.replaceChildren(...S.boot.products.map((p) => {
    const r = S.ranking.get(p.sku);
    return h("li", {}, h("button", { class: "item", type: "button", "aria-pressed": String(p.sku === S.selected), onclick: () => choose(p.sku) },
      p.image_url ? h("img", { src: p.image_url, alt: "", loading: "lazy" }) : h("span"),
      h("span", {}, h("div", { class: "n" }, p.name), p.price != null ? h("div", { class: "p" }, money(p)) : null),
      r ? h("span", { class: r.top_pick ? "badge" : "badge soft" }, r.top_pick ? `Best match ${r.percent}%` : `${r.percent}%`) : null));
  }));
  $("#list-title").textContent = S.boot.products.length > 1 ? "Other frames you can try" : "Frames you can try";
}
function renderVerdict(res) {
  const box = $("#verdict");
  if (!res || !res.face) { box.hidden = true; return; }
  const r = S.ranking.get(S.selected);
  box.replaceChildren(h("p", {}, h("strong", {}, `${res.face.label} face`), ` · ${res.face.summary}`), r && r.reason ? h("p", {}, r.reason) : null);
  box.hidden = false;
}

async function choose(sku) {
  if (sku === S.selected) return;
  S.selected = sku;
  renderSelected(); renderList(); renderVerdict(S.face);
  track("product_switched", sku);
  await applyProduct();
}
async function applyProduct() {
  const p = product(S.selected);
  if (S.view === "result") {
    try { await stage.setProduct({ sku: p.sku, model: p.model_url, cutout: BLANK, aspect: 1, anchor: { x: 0.5, y: 0.5 }, scale: 1 }); }
    catch (err) { toast(err.message); }
  } else if (S.view === "live") {
    try { live.setModel(await loadModel(p.model_url)); } catch (err) { toast(err.message); }
  }
  const i = S.boot.products.findIndex((x) => x.sku === S.selected);
  S.boot.products.slice(i + 1, i + 3).forEach((n) => preloadModel(n.model_url));
}

// ── photo flow ─────────────────────────────────────────────────────────────
const stage = new TryOnStage($("#stage-canvas"));
const live = new LiveTryOn($("#live-canvas"), {
  wsUrl: `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/v1/widget/track?s=${encodeURIComponent(token)}`,
  onStatus: (state) => {
    const hint = $("#live-hint");
    const texts = { starting: "Starting the camera…", no_face: "Look at the camera", unusable: "Turn your face towards the camera" };
    hint.hidden = !(state in texts);
    hint.textContent = texts[state] || "";
    if (state === "error") { toast("The live camera stopped. You can start it again."); stopLive(); }
  },
});

async function handleFile(file) {
  if (!file) return;
  let prepared;
  try { prepared = await prepareFile(file); } catch (err) { toast(err.message); return; }
  await analyze(prepared);
}

async function analyze({ canvas, blob }) {
  stopLive();
  setView("analyzing");
  const texts = ["Reading your face shape…", "Measuring proportions…", "Fitting the frames…"];
  let i = 0;
  const ticker = setInterval(() => { $("#analyzing-text").textContent = texts[++i % texts.length]; }, 1100);
  try {
    const form = new FormData();
    form.append("photo", blob, "photo.jpg");
    const res = await call("/api/v1/widget/analyze", { method: "POST", body: form });
    if (res.status === "reject") {
      const msg = (res.issues || []).map((x) => x.message).join(" ") || "We couldn't find a face in that photo.";
      setView("intake");
      $("#intake-title").textContent = "Let's try another photo";
      $("#intake-sub").textContent = msg;
      return;
    }
    S.face = res; S.photo = canvas;
    S.ranking = new Map((res.ranking || []).map((r) => [r.sku, r]));
    stage.siteName = S.boot.tenant.name;
    stage.setPhoto(canvas, res.placement, res.face.face_box, res.face.guide_points, res.pose3d);
    if (!stage.has3d) {
      setView("intake");
      $("#intake-title").textContent = "We need a straighter photo";
      $("#intake-sub").textContent = "The 3D fit needs your face looking at the camera with both eyes visible. Try another photo.";
      return;
    }
    const p = product(S.selected);
    await stage.setProduct({ sku: p.sku, model: p.model_url, cutout: BLANK, aspect: 1, anchor: { x: 0.5, y: 0.5 }, scale: 1 });
    await stage.setMode("3d");
    $("#ctl-size").value = 100; $("#ctl-lift").value = 0;
    setView("result");
    renderList(); renderVerdict(res);
  } catch (err) {
    setView("intake");
    $("#intake-title").textContent = "That didn't work";
    $("#intake-sub").textContent = err.message;
  } finally { clearInterval(ticker); }
}

// ── live camera ────────────────────────────────────────────────────────────
async function startLive() {
  if (S.live) return;
  S.live = true;
  const p = product(S.selected);
  setView("live");
  $("#btn-live2").hidden = true;
  $("#btn-save").dataset.mode = "live";
  try {
    live.siteName = S.boot.tenant.name;
    live.setAdjust(adjust());
    live.setModel(await loadModel(p.model_url));
    await live.start();
    $("#btn-live2").textContent = "Back to photo";
    $("#btn-live2").hidden = !S.photo;
    $("#btn-retake").textContent = "Use a photo";
  } catch (err) {
    S.live = false;
    toast(err.message);
    setView(S.photo ? "result" : "intake");
  }
}
function stopLive() {
  if (!S.live) return;
  live.stop();
  S.live = false;
  $("#btn-save").dataset.mode = "";
  $("#btn-retake").textContent = "New photo";
  $("#btn-live2").textContent = "Live camera";
}
const adjust = () => ({ size: +$("#ctl-size").value / 100, lift: -(+$("#ctl-lift").value / 100) * FACE_CM, shift: 0 });

// ── controls ───────────────────────────────────────────────────────────────
$("#ctl-size").addEventListener("input", (e) => { stage.set({ fit: e.target.value / 100 }); live.setAdjust(adjust()); });
$("#ctl-lift").addEventListener("input", (e) => { stage.set({ lift: e.target.value / 100 }); live.setAdjust(adjust()); });

const file = $("#file");
$("#btn-upload").addEventListener("click", () => file.click());
file.addEventListener("change", () => { handleFile(file.files[0]); file.value = ""; });
const drop = $("#drop");
drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); file.click(); } });
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => handleFile(e.dataTransfer.files[0]));
$("#btn-live").addEventListener("click", startLive);
$("#btn-live2").addEventListener("click", () => { if (S.live) { stopLive(); setView("result"); } else startLive(); });
$("#btn-retake").addEventListener("click", () => {
  if (S.live && S.photo) { stopLive(); setView("result"); return; }
  stopLive();
  $("#intake-title").textContent = "See them on your face";
  $("#intake-sub").textContent = "Upload a clear, front-facing photo. It is analysed for the fit and never stored.";
  setView("intake");
});
$("#btn-save").addEventListener("click", async () => {
  const blob = await (S.live ? live.snapshot() : stage.toBlob());
  if (!blob) return;
  const a = h("a", { href: URL.createObjectURL(blob), download: `try-on-${S.selected}.jpg` });
  document.body.append(a); a.click(); a.remove();
  track("snapshot_saved");
});
$("#btn-close").addEventListener("click", () => { stopLive(); toHost({ type: "close" }); });
$("#btn-err").addEventListener("click", () => { stopLive(); toHost({ type: "close" }); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { stopLive(); toHost({ type: "close" }); } });
window.addEventListener("pagehide", () => stopLive());

// ── start ──────────────────────────────────────────────────────────────────
(async function start() {
  setView("loading");
  if (!token) { fail("This link is not valid", "Open the try-on from the retailer's product page."); return; }
  try {
    S.boot = await call("/api/v1/widget/bootstrap");
  } catch (err) {
    fail("Virtual try-on isn't available", err.message);
    return;
  }
  S.selected = S.boot.selected;
  applyTheme(S.boot.settings, S.boot.tenant);
  renderSelected(); renderList();
  if (S.boot.live_camera && liveOk()) $("#btn-live").hidden = false;
  if (!S.boot.face_model) $("#intake-sub").textContent = "The face-analysis model is not available on this server, so photo try-on is off.";
  setView("intake");
  preloadModel(product(S.selected).model_url);
  toHost({ type: "ready" });
})();
