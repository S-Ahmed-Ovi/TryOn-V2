// TryOn hosted widget: runs inside the iframe the SDK opens on a retailer's website.
// Sunglasses keep the original engine (photo -> face shape + head pose -> stage.js, live -> live3d.js glasses path).
// Every other category goes through the rendering adapters (static/engine): same camera and server tracking, a
// category-specific placement. Talks to the SDK on the host page with postMessage (protocol v1 or v2, see WIDGET_EVENTS.md).
import { createAdapter } from "../engine/engine.js";
import { GenericTryOn, TEXTS } from "./generic.js";
import { LiveTryOn } from "../js/live3d.js";
import { BrowserTracker, browserTrackingPossible } from "../js/browser_tracker.js";
import { EventBuffer } from "./events.js";
import { loadModel, preloadModel } from "../js/models.js";
import { prepareFile } from "../js/photo.js";
import { TryOnStage } from "../js/stage.js";
import { $, h, toast } from "../js/ui.js";

const params = new URLSearchParams(location.search);
const token = params.get("s") || "";
const BLANK = "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==";   // the 3D view does not need the flat picture
const FACE_CM = 14.4;

const S = { boot: null, selected: null, ranking: new Map(), photo: null, face: null, live: false, view: "loading", protocol: 1, recs: null };
const LIST_TITLES = { sunglasses: "Frames you can try", headwear: "Hats you can try", earrings: "Earrings you can try", clothing: "Pieces you can try" };
// the calibrated sunglasses flow (stage.js) is for 3D sunglasses; image try-on (3.2) always uses the category adapters
const isGeneric = () => !!S.boot && (product(S.selected).category !== "sunglasses" || product(S.selected).kind === "image");
let hostOrigin = "";
try { hostOrigin = JSON.parse(atob(token.split(".")[0].replace(/-/g, "+").replace(/_/g, "/"))).org || ""; } catch { /* invalid token: handled by the server */ }

// ── talking to the SDK on the retailer's page ─────────────────────────────
const V1_TYPES = new Set(["ready", "close", "error", "navigate"]);      // what the 1.x loader understands
function toHost(message) {
  if (window.parent === window || !hostOrigin) return;
  if (S.protocol < 2 && !V1_TYPES.has(message.type)) return;
  window.parent.postMessage({ ns: "tryon-widget", v: S.protocol, ...message }, hostOrigin);   // only ever to the origin this session was opened for
}
window.addEventListener("message", (ev) => {
  if (ev.origin !== hostOrigin || ev.source !== window.parent) return;
  const d = ev.data;
  if (!d || d.ns !== "tryon-sdk" || (d.v !== 1 && d.v !== 2) || typeof d.type !== "string") return;
  if (d.type === "init" && d.v === 2) {
    S.protocol = 2;                                                  // the 2.x SDK: send the full event set from now on
    toHost({ type: "product_changed", productId: S.selected, category: S.boot && product(S.selected).category });
  } else if (d.type === "switch_product" && d.v === 2 && typeof d.productId === "string") {
    const target = S.boot && S.boot.products.find((p) => p.sku === d.productId);
    if (target) choose(target.sku);
    else toHost({ type: "error", code: "product_unavailable", message: "That product can't be tried on in this window." });
  } else if (d.type === "close") {
    stopLive();
  }
});

// ── API ────────────────────────────────────────────────────────────────────
async function call(path, options = {}, retried = false) {
  let res;
  try { res = await fetch(path, { ...options, headers: { Authorization: `Bearer ${token}`, ...(options.headers || {}) } }); }
  catch { throw new Error("We can't reach TryOn. Check your connection and try again."); }
  if (res.status === 429 && !retried && (!options.method || options.method === "GET")) {
    // very busy: wait as long as the server asks (at most 5 s) and try once more, without bothering the shopper
    const wait = Math.min(5, Math.max(1, +res.headers.get("Retry-After") || 2));
    await new Promise((r) => setTimeout(r, wait * 1000));
    return call(path, options, true);
  }
  let body = null;
  try { body = await res.json(); } catch { /* not JSON */ }
  if (res.status === 429) throw Object.assign(new Error("Lots of shoppers are trying things on right now. Please try again in a few seconds."), { status: 429 });
  if (!res.ok) throw Object.assign(new Error((body && typeof body.detail === "string" && body.detail) || `TryOn had a problem (${res.status}).`), { status: res.status });
  return body;
}
// 3.1: events are collected and sent a few at a time (and with sendBeacon when the window closes), not one request each.
const events = new EventBuffer({ url: "/api/v1/widget/events", token });
const track = (type, sku, detail) => events.push(type, sku || S.selected, detail);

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

function applyCategoryTexts() {
  const p = product(S.selected);
  const t = TEXTS[p.category] || TEXTS.sunglasses;
  $("#intake-title").textContent = t.title;
  $("#intake-sub").textContent = t.sub;
  const tips = $(".tips");
  if (tips) tips.replaceChildren(...(S.boot.category && S.boot.category.shopper_hint ? [h("li", {}, S.boot.category.shopper_hint)] : []));
  $("#list-title").textContent = LIST_TITLES[p.category] || "Products you can try";
  const note = $("#quality");
  if (note) {
    const cat = S.boot.category || {};
    note.hidden = !(cat.quality === "estimated" && S.boot.settings.behavior.show_quality_notice);
    note.textContent = cat.limitations ? cat.limitations[0] : "";
  }
  document.body.dataset.category = p.category;
}

// ── views ──────────────────────────────────────────────────────────────────
function setView(view) {
  S.view = view;
  $("#stage").dataset.view = view;
  $("#toolbar").hidden = !(view === "result" || view === "live" || view === "photo");
  $("#btn-live2").hidden = !(S.boot && S.boot.live_camera && liveOk() && cameraAllowed() && (view === "result" || view === "photo"));
  $("#btn-save").hidden = !(S.boot && S.boot.settings.behavior.allow_snapshot);
  toHost({ type: "view", view });
}
const liveOk = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia) && window.isSecureContext;
const cameraAllowed = () => !S.boot || S.boot.settings.camera.allow_live !== false;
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
  box.replaceChildren(...[
    p.image_url ? h("img", { src: p.image_url, alt: "" }) : null,
    h("div", {}, h("h2", {}, p.name), p.price != null && S.boot.settings.behavior.show_prices ? h("p", { class: "price" }, money(p)) : null,
      h("button", { class: "view-product", type: "button", onclick: () => toHost({ type: "navigate", sku: p.sku }) }, "View product"))].filter(Boolean));
}
function renderList() {
  const ul = $("#list");
  ul.replaceChildren(...S.boot.products.map((p) => {
    const r = S.ranking.get(p.sku);
    return h("li", {}, h("button", { class: "item", type: "button", "aria-pressed": String(p.sku === S.selected), onclick: () => choose(p.sku) },
      p.image_url ? h("img", { src: p.image_url, alt: "", loading: "lazy" }) : h("span"),
      h("span", {}, h("div", { class: "n" }, p.name), p.price != null && S.boot.settings.behavior.show_prices ? h("div", { class: "p" }, money(p)) : null),
      r ? h("span", { class: r.top_pick && r.percent >= 80 ? "badge" : "badge soft" }, r.top_pick && r.percent >= 80 ? `Best match ${r.percent}%` : `${r.percent}% match`) : null));
  }));
  $("#list-title").textContent = LIST_TITLES[product(S.selected).category] || "Products you can try";
}

// ── AI recommendations (only when the merchant switched them on) ───────────
function faceForRecs(res) {
  const f = res && res.face;
  if (!f || !f.shape) return null;
  const probabilities = Array.isArray(f.probabilities) ? Object.fromEntries(f.probabilities.map((x) => [x.shape, x.p])) : f.probabilities || null;
  return { shape: f.shape, probabilities, measurements: f.measurements || null };
}
async function loadRecommendations(res) {
  S.recs = null; renderRecs();
  if (!S.boot.ai || !S.boot.ai.enabled || !res) return;
  const p = product(S.selected);
  const face = faceForRecs(res), body = res.body || null;
  if (!face && !body) return;
  try {
    const r = await call("/api/v1/widget/recommendations", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sku: p.sku, face, body, limit: 8 }) });
    if (!r.available) return;
    const sameTracker = r.picks.filter((x) => { const q = product(x.sku); return q && q.tracker === p.tracker; }).slice(0, 4);
    S.recs = { ...r, picks: sameTracker };
    S.ranking = new Map(sameTracker.map((x) => [x.sku, x]));
    renderRecs(); renderList();
  } catch { /* recommendations are optional: the try-on goes on without them */ }
}
function renderRecs() {
  const box = $("#recs");
  if (!box) return;
  const r = S.recs;
  if (!r || !r.picks.length) { box.hidden = true; box.replaceChildren(); return; }
  const who = r.shopper && r.shopper.face_shape ? `Picked for your ${r.shopper.face_shape.label.toLowerCase()} face shape`
    : r.shopper && r.shopper.body ? `Picked for your proportions (estimated)` : "Popular with other shoppers";
  box.replaceChildren(...[h("h3", { class: "side-title" }, "Recommended for you"), h("p", { class: "recs-sub muted" }, who),
    h("ul", { class: "recs" }, r.picks.map((x) => {
      const q = product(x.sku);
      return h("li", {}, h("button", { class: "rec", type: "button", "aria-pressed": String(x.sku === S.selected), onclick: () => { track("recommendation_clicked", x.sku); choose(x.sku); } },
        q.image_url ? h("img", { src: q.image_url, alt: "", loading: "lazy" }) : h("span", { class: "rec-ph" }),
        h("span", { class: "rec-body" }, h("span", { class: "n" }, q.name), h("span", { class: "why" }, x.reason)),
        h("span", { class: x.percent >= 80 ? "badge" : "badge soft" }, `${x.percent}%`)));
    })),
    r.ai_written ? h("p", { class: "recs-note muted" }, "Reasons written with AI from your face shape or proportions only. Your photo is never shared.") : null].filter(Boolean));
  box.hidden = false;
}
function renderVerdict(res) {
  const box = $("#verdict");
  if (!res || !res.face) { box.hidden = true; return; }
  const r = S.ranking.get(S.selected);
  box.replaceChildren(...[h("p", {}, h("strong", {}, `${res.face.label} face`), ` · ${res.face.summary}`), r && r.reason ? h("p", {}, r.reason) : null].filter(Boolean));
  box.hidden = false;
}

async function choose(sku) {
  if (sku === S.selected) return;
  S.selected = sku;
  renderSelected(); renderList(); renderVerdict(S.face); renderRecs();
  track("product_switched", sku);
  toHost({ type: "product_changed", productId: sku, category: product(sku).category });
  await applyProduct();
}
async function applyProduct() {
  const p = product(S.selected);
  if (isGeneric()) {
    try {
      await generic.setProduct(p);
      if (S.live) live.setAdapter(generic.adapter);
    } catch (err) { toast(err.message); track("render_error", p.sku, err.message); }
    return;
  }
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
const generic = new GenericTryOn($("#photo-canvas"));
const live = new LiveTryOn($("#live-canvas"), {
  wsUrl: null,
  onStatus: (state, detail) => {
    const hint = $("#live-hint");
    const body = isGeneric() && product(S.selected).tracker === "pose";
    const texts = { starting: "Starting the camera…", no_face: body ? "Step back so your upper body is in view" : "Look at the camera",
      unusable: detail || (body ? "Face the camera with your shoulders and hips in view" : "Turn your face towards the camera") };
    if (state === "waiting") texts.waiting = detail || "Lots of people are trying things on right now. One moment…";
    hint.hidden = !(state in texts);
    hint.textContent = texts[state] || "";
    toHost({ type: "tracking", state });
    if (state === "error") { toast("The live camera stopped. You can start it again."); stopLive(); }
  },
});

async function handleFile(file) {
  if (!file) return;
  let prepared;
  try { prepared = await prepareFile(file); } catch (err) { toast(err.message); return; }
  await analyze(prepared);
}

async function analyzeGeneric({ canvas, blob }) {
  stopLive();
  setView("analyzing");
  const p = product(S.selected);
  const texts = (TEXTS[p.category] || TEXTS.headwear).analyzing;
  let i = 0;
  $("#analyzing-text").textContent = texts[0];
  const ticker = setInterval(() => { $("#analyzing-text").textContent = texts[++i % texts.length]; }, 1100);
  toHost({ type: "loading", stage: "analyzing" });
  try {
    const form = new FormData();
    form.append("photo", blob, "photo.jpg");
    const res = await call(`/api/v1/widget/analyze?sku=${encodeURIComponent(p.sku)}`, { method: "POST", body: form });
    if (res.status === "reject") {
      const msg = (res.issues || []).map((x) => x.message).join(" ") || "We couldn't use that photo.";
      setView("intake");
      $("#intake-title").textContent = "Let's try another photo";
      $("#intake-sub").textContent = msg;
      return;
    }
    const tracking = p.tracker === "pose" ? { body: res.body } : { pose: res.pose || res.pose3d };
    if (p.tracker === "face" && (!tracking.pose || tracking.pose.usable === false)) {
      setView("intake");
      $("#intake-title").textContent = "We need a straighter photo";
      $("#intake-sub").textContent = "Face the camera with your whole face visible, then try again.";
      return;
    }
    S.photo = canvas;
    await generic.setProduct(p);
    generic.setAdjust({ size: 1, lift: 0 });
    $("#ctl-size").value = 100; $("#ctl-lift").value = 0;
    generic.setPhoto(canvas, tracking);
    const out = generic.lastStatus;
    if (out && out.status !== "ok") {
      setView("intake");
      $("#intake-title").textContent = "Let's try another photo";
      $("#intake-sub").textContent = out.message || "We couldn't place the product on that photo.";
      return;
    }
    setView("photo");
    track("mode_photo");
    loadRecommendations(res);
  } catch (err) {
    setView("intake");
    $("#intake-title").textContent = "That didn't work";
    $("#intake-sub").textContent = err.message;
    toHost({ type: "error", code: err.status === 503 ? "tracker_unavailable" : "analysis_failed", message: err.message });
  } finally { clearInterval(ticker); }
}

async function analyze(prepared) {
  if (isGeneric()) return analyzeGeneric(prepared);
  const { canvas, blob } = prepared;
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
    loadRecommendations(res);
  } catch (err) {
    setView("intake");
    $("#intake-title").textContent = "That didn't work";
    $("#intake-sub").textContent = err.message;
  } finally { clearInterval(ticker); }
}

// ── live camera ────────────────────────────────────────────────────────────
const trackers = {};                    // kind -> BrowserTracker (made once per widget, reused across products)
const LIVE = { since: 0, tracking: "" };
const wsBase = () => `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/v1/widget/track?s=${encodeURIComponent(token)}&wait=1`;

/** 3.1: track the camera on this device when the store allows it and the browser can; else (or if it fails) the server. */
async function chooseTracking(kind) {
  const info = S.boot.tracking || {};
  const model = kind === "pose" ? info.pose_model_url : info.face_model_url;
  if (!info.browser || !model || !browserTrackingPossible()) return null;
  try {
    if (!trackers[kind]) {
      $("#live-hint").hidden = false;
      $("#live-hint").textContent = "Getting the camera ready on your device…";
      const tr = new BrowserTracker(kind, info);
      await tr.init();
      trackers[kind] = tr;
    }
    return trackers[kind];
  } catch (err) {
    track("camera_error", S.selected, `browser tracking unavailable: ${String(err && err.message || err).slice(0, 150)}`);
    return null;                                          // the server tracks instead
  }
}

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
    const kind = isGeneric() ? p.tracker : "face";
    if (isGeneric()) {
      await generic.setProduct(p);
      live.setAdapter(generic.adapter);
    } else {
      live.setModel(await loadModel(p.model_url));
    }
    live.useBrowser(await chooseTracking(kind));
    live.wsUrl = isGeneric() ? `${wsBase()}&tracker=${p.tracker}` : wsBase();
    toHost({ type: "loading", stage: "camera" });
    await live.start();
    LIVE.since = performance.now(); LIVE.tracking = live.tracking;
    if (live.tracking === "browser") track("live_started", S.selected, `browser:${kind}`);
    track("mode_live");
    $("#btn-live2").textContent = "Back to photo";
    $("#btn-live2").hidden = !S.photo;
    $("#btn-retake").textContent = "Use a photo";
  } catch (err) {
    S.live = false;
    toast(err.message);
    const denied = /blocked|allow the camera/i.test(err.message);
    track(denied ? "camera_denied" : "camera_error", S.selected, err.message.slice(0, 190));
    toHost({ type: "camera_error", code: denied ? "camera_denied" : "camera_unavailable", message: err.message });
    setView(S.photo ? (isGeneric() ? "photo" : "result") : "intake");
  }
}
function stopLive() {
  if (!S.live) return;
  live.stop();
  S.live = false;
  if (LIVE.tracking === "browser" && LIVE.since) {
    track("live_stopped", S.selected, `browser:${Math.round((performance.now() - LIVE.since) / 1000)}`);
  }
  LIVE.since = 0;
  $("#btn-save").dataset.mode = "";
  $("#btn-retake").textContent = "New photo";
  $("#btn-live2").textContent = "Live camera";
}
const adjust = () => ({ size: +$("#ctl-size").value / 100, lift: -(+$("#ctl-lift").value / 100) * FACE_CM, shift: 0 });

// ── controls ───────────────────────────────────────────────────────────────
const adjustGeneric = () => ({ size: +$("#ctl-size").value / 100, lift: -(+$("#ctl-lift").value / 100) * 4 });
$("#ctl-size").addEventListener("input", (e) => {
  if (isGeneric()) { generic.setAdjust(adjustGeneric()); if (generic.adapter) generic.adapter.setAdjust(adjustGeneric()); return; }
  stage.set({ fit: e.target.value / 100 }); live.setAdjust(adjust());
});
$("#ctl-lift").addEventListener("input", (e) => {
  if (isGeneric()) { generic.setAdjust(adjustGeneric()); if (generic.adapter) generic.adapter.setAdjust(adjustGeneric()); return; }
  stage.set({ lift: e.target.value / 100 }); live.setAdjust(adjust());
});

const file = $("#file");
$("#btn-upload").addEventListener("click", () => file.click());
file.addEventListener("change", () => { handleFile(file.files[0]); file.value = ""; });
const drop = $("#drop");
drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); file.click(); } });
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => handleFile(e.dataTransfer.files[0]));
$("#btn-live").addEventListener("click", startLive);
$("#btn-live2").addEventListener("click", () => { if (S.live) { stopLive(); setView(isGeneric() ? "photo" : "result"); } else startLive(); });
$("#btn-retake").addEventListener("click", () => {
  if (S.live && S.photo) { stopLive(); setView(isGeneric() ? "photo" : "result"); return; }
  stopLive();
  applyCategoryTexts();
  S.recs = null; renderRecs();
  setView("intake");
});
$("#btn-save").addEventListener("click", async () => {
  const blob = await (S.live ? live.snapshot() : isGeneric() ? generic.toBlob(S.boot.tenant.name) : stage.toBlob());
  if (!blob) return;
  toHost({ type: "snapshot", productId: S.selected });
  const a = h("a", { href: URL.createObjectURL(blob), download: `try-on-${S.selected}.jpg` });
  document.body.append(a); a.click(); a.remove();
  track("snapshot_saved");
});
const closeWidget = () => { stopLive(); if (S.boot) track("widget_closed"); events.flush(true); toHost({ type: "close" }); };
$("#btn-close").addEventListener("click", closeWidget);
$("#btn-err").addEventListener("click", closeWidget);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeWidget(); });
window.addEventListener("pagehide", () => { stopLive(); events.flush(true); });
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") events.flush(true); });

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
  applyCategoryTexts();
  renderSelected(); renderList();
  const cam = S.boot.settings.camera;
  if (S.boot.live_camera && liveOk() && cam.allow_live) $("#btn-live").hidden = false;
  if (!cam.allow_photo) $("#btn-upload").hidden = true;
  if (!S.boot.settings.behavior.show_product_list || S.boot.products.length < 2) { $("#list").hidden = true; $("#list-title").hidden = true; }
  if (!S.boot.face_model && product(S.selected).tracker === "face") $("#intake-sub").textContent = "The face-analysis model is not available on this server, so photo try-on is off.";
  setView("intake");
  const first = product(S.selected);
  if (isGeneric()) generic.setProduct(first).catch((err) => toast(err.message)); else preloadModel(first.model_url);
  toHost({ type: "ready", productId: S.selected, category: first.category });
  if (cam.default_mode === "live" && !$("#btn-live").hidden) startLive();
})();
