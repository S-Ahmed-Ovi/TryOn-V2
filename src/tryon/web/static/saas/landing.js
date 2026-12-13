// TryOn landing page: navigation, scroll reveals, the before/after comparison, the tagline reveal, and the live preview.
// The live preview places products on a tracked portrait (tools/render_landing_photo.py) with the real category adapters
// and CPU renderer that run in the widget. Nothing in it is a video or a mock-up.
import { parseGLB } from "../js/soft3d/glb.js";
import { createAdapter } from "../engine/engine.js";
import { compose, decodeImage } from "../engine/compose.js";

const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
const ease = (t) => 1 - Math.pow(1 - t, 4);           // decelerating, close to cubic-bezier(0.22, 1, 0.36, 1)

// ── mobile menu ───────────────────────────────────────────────────────────
const toggle = document.querySelector(".menu-toggle");
const menu = document.getElementById("menu");
function setMenu(open) {
  toggle.setAttribute("aria-expanded", String(open));
  toggle.setAttribute("aria-label", open ? "Close menu" : "Open menu");
  document.body.style.overflow = open ? "hidden" : "";
  if (open) {
    menu.hidden = false;
    const links = [...menu.querySelectorAll("a")];
    const step = Math.min(60, 400 / links.length);      // one after another, the whole sequence within 400 ms
    links.forEach((a, i) => { a.style.transitionDelay = `${Math.round(i * step)}ms`; });
    requestAnimationFrame(() => menu.classList.add("open"));
    links[0]?.focus({ preventScroll: true });
  } else {
    menu.classList.remove("open");
    menu.querySelectorAll("a").forEach((a) => { a.style.transitionDelay = "0ms"; });
    setTimeout(() => { if (toggle.getAttribute("aria-expanded") === "false") menu.hidden = true; }, 300);
  }
}
toggle.addEventListener("click", () => setMenu(toggle.getAttribute("aria-expanded") !== "true"));
menu.addEventListener("click", (e) => { if (e.target.closest("a")) setMenu(false); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && toggle.getAttribute("aria-expanded") === "true") { setMenu(false); toggle.focus(); } });

// ── current section in the navigation ─────────────────────────────────────
const navLinks = [...document.querySelectorAll(".nav-links a")];
const sections = navLinks.map((a) => document.querySelector(a.getAttribute("href"))).filter(Boolean);
const seen = new Map();
const sectionObserver = new IntersectionObserver((entries) => {
  entries.forEach((e) => seen.set(e.target.id, e.isIntersecting));
  const current = sections.find((s) => seen.get(s.id));
  navLinks.forEach((a) => a.setAttribute("aria-current", String(!!current && a.getAttribute("href") === `#${current.id}`)));
}, { rootMargin: "-45% 0px -50% 0px" });
sections.forEach((s) => sectionObserver.observe(s));

// ── scroll reveals: once, on the way down ─────────────────────────────────
const revealer = new IntersectionObserver((entries) => {
  entries.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("in"); revealer.unobserve(e.target); } });
}, { rootMargin: "0px 0px -10% 0px" });
document.querySelectorAll(".reveal").forEach((el) => revealer.observe(el));

// ── before / after comparison ─────────────────────────────────────────────
const compare = document.getElementById("compare");
const range = compare.querySelector(".compare-range");
const callouts = [...compare.querySelectorAll("[data-callout]")];
const POINTS = { glasses: 0.42, cap: 0.40, earring: 0.645 };   // x of each product in the picture (photo.json from tools/render_landing_photo.py)
function setPos(p) {
  compare.style.setProperty("--pos", p.toFixed(4));
  callouts.forEach((el) => el.classList.toggle("off", POINTS[el.dataset.callout] > p));
}
range.addEventListener("input", () => { intro = null; setPos(range.value / 100); });
let intro = null;
if (!reduce) {
  setPos(0.12);
  const io = new IntersectionObserver(([e]) => {
    if (!e.isIntersecting) return;
    io.disconnect();
    const t0 = performance.now(), from = 0.12, to = 0.78, dur = 1600;
    intro = (t) => {
      if (!intro) return;
      const k = Math.min(1, (t - t0 - 350) / dur);
      if (k > 0) { const p = from + (to - from) * ease(k); setPos(p); range.value = Math.round(p * 100); }
      if (k < 1) requestAnimationFrame(intro);
    };
    requestAnimationFrame(intro);
  }, { threshold: 0.4 });
  io.observe(compare);
} else {
  setPos(0.78);
}

// ── tagline: each word lights up as it crosses a line two thirds down the screen ──
const tagline = document.getElementById("tagline");
(function splitWords(node) {
  for (const child of [...node.childNodes]) {
    if (child.nodeType === Node.TEXT_NODE) {
      const frag = document.createDocumentFragment();
      child.textContent.split(/(\s+)/).forEach((part) => {
        if (!part) return;
        if (/^\s+$/.test(part)) { frag.append(part); return; }
        const s = document.createElement("span");
        s.className = "w"; s.textContent = part;
        frag.append(s);
      });
      child.replaceWith(frag);
    } else if (child.nodeType === Node.ELEMENT_NODE && child.tagName !== "BR") splitWords(child);
  }
})(tagline);
const words = [...tagline.querySelectorAll(".w")];
if (reduce) words.forEach((w) => w.classList.add("on"));
else {
  const wordObserver = new IntersectionObserver((entries) => {
    entries.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("on"); wordObserver.unobserve(e.target); } });
  }, { rootMargin: "0px 0px -33% 0px", threshold: 1 });
  words.forEach((w) => wordObserver.observe(w));
}

// ── copy the code sample ──────────────────────────────────────────────────
document.querySelectorAll("[data-copy]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const label = btn.querySelector("span");
    try {
      await navigator.clipboard.writeText(document.getElementById(btn.dataset.copy).innerText);
      label.textContent = "Copied";
    } catch {
      label.textContent = "Select and copy";
    }
    setTimeout(() => { label.textContent = "Copy"; }, 2000);
  });
});

// ── the demo: three modes in the same frame ───────────────────────────────
//   viewer: real 3D (WebGL, three.js), loaded only when the section is within 300 px of the screen and WebGL exists
//   face:   products placed on a tracked portrait by the real category adapters and the CPU renderer of the widget
//   camera: the visitor's own camera, tracked entirely in their browser (never the server's live tracking), after a click
const canvas = document.getElementById("mirror-canvas");
const mirror = document.getElementById("mirror");
const note = document.getElementById("mirror-note");
const anchorNote = document.getElementById("anchor-note");
const swatches = document.getElementById("swatches");
const sliders = document.getElementById("demo-sliders");
const sizeCtl = document.getElementById("demo-size"), liftCtl = document.getElementById("demo-lift");
const tabs = [...document.querySelectorAll(".tabs [data-cat]")];
const modeTabs = [...document.querySelectorAll(".modes [data-mode]")];
const ctx = canvas.getContext("2d");

const SUN_CFG = { schema: "tryon.tracking/1", category: "sunglasses", anchor: "eyes", units: "m", pivot: [0, 0, 0], rotation: [0, 0, 0], scale: 1,
  offset: [0, 0, 0], occlusion: { head: true }, options: { tilt_deg: 4 } };
const PRODUCTS = {
  sunglasses: [
    { name: "Gold aviator", sku: "SUN-DEMO-01" },
    { name: "Round tortoise", sku: "SUN-DEMO-02" },
  ],
  headwear: [
    { name: "Six panel cap", sku: "CAP-DEMO-01" },
    { name: "Bucket hat", sku: "HAT-DEMO-01" },
  ],
  earrings: [
    { name: "Gold hoops", sku: "EAR-DEMO-01" },
    { name: "Pearl drops", sku: "EAR-DEMO-02" },
  ],
  clothing: [
    { name: "Wrap dress", sku: "DRS-DEMO-01" },
    { name: "Simple top", sku: "TOP-DEMO-01" },
    { name: "Knit top", sku: "TOP-DEMO-02" },
  ],
};
for (const [cat, list] of Object.entries(PRODUCTS)) for (const p of list) Object.assign(p, { category: cat, url: `/demo-models/${p.sku}.glb`, web: `/demo-models/web/${p.sku}.glb` });
const NOTES = {
  sunglasses: "Tracked from 478 face points. Demo models; your own 3D models go here.",
  headwear: "Tracked. Demo models; your own 3D models go here.",
  earrings: "Estimated from the shape of the face. Demo models.",
  clothing: "Clothing is tracked on the body (33 points), so it is shown in 3D here.",
};
const ANCHOR = {
  sunglasses: "Anchors on the eyes and the bridge of the nose, and follows every turn and tilt of the head.",
  headwear: "Anchors on the crown of the head: it turns and tilts with the head, and the head hides the back of the cap.",
  earrings: "Hangs from both earlobes, placed from the shape of the face, and swings a little as the head moves.",
  clothing: "Pinned to the shoulders and hips from the body's landmarks and scaled to the shopper's proportions.",
};

const loadModel = (url) => fetch(url).then((r) => { if (!r.ok) throw new Error(url); return r.arrayBuffer(); }).then((b) => parseGLB(b, { decodeImage }));
let photo = null, tracking = null, manifest = null, cat = "sunglasses", pick = 0, token = 0, mode = "viewer";
let viewer = null, viewerLoading = null, webgl = null, camMod = null;
const full = document.createElement("canvas");
const adapters = new Map();
const product = () => PRODUCTS[cat][pick];
const configOf = async (p) => {
  if (p.category === "sunglasses") return SUN_CFG;
  if (!manifest) manifest = await fetch("/demo-models/manifest.json").then((r) => r.json());
  return manifest.models.find((m) => m.sku === p.sku).tracking;
};
const adjustNow = () => ({ size: +sizeCtl.value / 100, lift: -(+liftCtl.value / 100) * 4 });

async function adapterFor(c, p) {
  if (adapters.has(p.url)) return adapters.get(p.url);
  const a = createAdapter(c, { loadModel });
  await a.load(c === "earrings" ? { pair: p.url } : { main: p.url }, await configOf(p));
  adapters.set(p.url, a);
  return a;
}

// ── mode B: on a face ──
async function drawFace() {
  const my = ++token;
  if (!photo) return;
  const p = product();
  let a;
  try { a = await adapterFor(cat, p); } catch { note.textContent = "This demo model isn't installed on this server. Run the demo model script to add it."; return; }
  if (my !== token) return;
  a.setAdjust(adjustNow());
  // place the product on the whole photo (the tracking result is for the whole frame), then show the head and shoulders
  full.getContext("2d").drawImage(photo, 0, 0, full.width, full.height);
  compose(full.getContext("2d"), a.render({ pose: tracking.pose }, full.width, full.height, { ss: 2 }));
  const [x, y, w, h] = tracking.crop;
  ctx.drawImage(full, x, y, w, h, 0, 0, canvas.width, canvas.height);
}
let facePromise = null;
function loadFace() {
  if (!facePromise) {
    const img = new Image();
    img.decoding = "async";
    img.src = "/static/saas/landing/photo-live.webp";
    facePromise = Promise.all([img.decode().then(() => img), fetch("/static/saas/landing/photo-live.json").then((r) => r.json())]).then(([im, t]) => {
      photo = im; tracking = t;
      full.width = t.w; full.height = t.h;
      canvas.width = Math.round(t.crop[2]); canvas.height = Math.round(t.crop[3]);
      return drawFace();
    }).then(() => mirror.classList.add("ready"))
      .catch(() => { facePromise = null; note.textContent = "The face preview couldn't load. Refresh the page to try again."; });
  }
  return facePromise;
}

// ── mode A: 3D viewer ──
const progress = document.getElementById("viewer-progress");
const tap = document.getElementById("viewer-tap");
const coarse = matchMedia("(pointer: coarse)").matches;
function loadViewer() {
  if (viewerLoading) return viewerLoading;
  viewerLoading = import("./landing-viewer.js").then(async (m) => {
    if (webgl === null) webgl = m.webglAvailable();
    if (!webgl) throw new Error("no-webgl");
    viewer = await m.createViewer(document.getElementById("viewer"), {
      onProgress: (f) => { progress.classList.toggle("done", f >= 1); progress.querySelector("i").style.width = `${Math.round(f * 100)}%`; progress.setAttribute("aria-valuenow", String(Math.round(f * 100))); },
      onError: () => { note.textContent = "This 3D model couldn't load. Pick another one."; },
    });
    if (coarse) { viewer.setEnabled(false); tap.hidden = false; }   // no scroll trap on phones: one tap turns the viewer on
    return viewer;
  });
  viewerLoading.catch(() => {
    viewerLoading = null; webgl = false;
    modeTabs.find((b) => b.dataset.mode === "viewer").hidden = true;
    setMode("face");
    note.textContent = "Your browser can't show 3D here (no WebGL), so here is the try-on on a face instead.";
  });
  return viewerLoading;
}
tap.addEventListener("click", () => { if (viewer) { viewer.setEnabled(true); tap.hidden = true; viewer.canvas.focus({ preventScroll: true }); } });
document.getElementById("viewer-reset").addEventListener("click", () => viewer && viewer.reset());
async function showViewer() {
  const v = await loadViewer().catch(() => null);
  if (v && mode === "viewer") v.show(product().web);
}

// ── mode C: your camera ──
const camStart = document.getElementById("camera-start"), camStop = document.getElementById("camera-stop");
const camGo = document.getElementById("camera-go");
camGo.addEventListener("click", async () => {
  camGo.disabled = true;
  try {
    camMod = camMod || await import("./landing-camera.js");
    if (!camMod.cameraPossible()) throw new Error("This browser can't run the camera try-on. Try the 3D viewer instead.");
    const p = product();
    camStart.hidden = true;
    await camMod.startCamera(document.getElementById("camera-canvas"), p, await configOf(p), (t) => { note.textContent = t; });
    camMod.setAdjust(adjustNow());
    camStop.hidden = false;
  } catch (err) {
    camStart.hidden = false;
    note.textContent = err.message || "The camera couldn't start.";
  } finally { camGo.disabled = false; }
});
function stopCam() { if (camMod) camMod.stopCamera(); camStop.hidden = true; camStart.hidden = false; }
camStop.addEventListener("click", () => { stopCam(); note.textContent = "Camera stopped."; });

// ── controls ──
function renderSwatches() {
  swatches.replaceChildren(...PRODUCTS[cat].map((p, i) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "button-sm"; b.textContent = p.name;
    b.setAttribute("aria-pressed", String(i === pick));
    b.addEventListener("click", () => { pick = i; renderSwatches(); refresh(); });
    return b;
  }));
  anchorNote.textContent = ANCHOR[cat];
  note.textContent = mode === "viewer" ? "Drag to turn, pinch or scroll to zoom, right-drag to move. Arrow keys work too." : NOTES[cat];
}
function refresh() {
  if (mode === "viewer") showViewer();
  else if (mode === "face") drawFace();
  else if (camMod && camMod.running()) configOf(product()).then((c) => camMod.switchProduct(product(), c)).catch(() => {});
}
function select(c) {
  cat = c; pick = 0;
  tabs.forEach((b) => { const on = b.dataset.cat === c; b.setAttribute("aria-selected", String(on)); b.tabIndex = on ? 0 : -1; });
  renderSwatches();
  refresh();
}
function setMode(m) {
  if (m !== "camera") stopCam();
  mode = m;
  mirror.dataset.mode = m;
  modeTabs.forEach((b) => { const on = b.dataset.mode === m; b.setAttribute("aria-selected", String(on)); b.tabIndex = on ? 0 : -1; });
  // clothing needs a body: only the 3D viewer shows it
  tabs.find((b) => b.dataset.cat === "clothing").hidden = m !== "viewer";
  sliders.hidden = m === "viewer";
  if (m !== "viewer" && cat === "clothing") return select("sunglasses");
  if (m === "face") loadFace();
  renderSwatches();
  refresh();
}
const arrowNav = (list, onPick) => list.forEach((b, i) => b.addEventListener("keydown", (e) => {
  if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
  e.preventDefault();
  const vis = list.filter((x) => !x.hidden);
  const k = vis.indexOf(b);
  const next = vis[(k + (e.key === "ArrowRight" ? 1 : vis.length - 1)) % vis.length];
  next.focus(); onPick(next);
}));
tabs.forEach((b) => b.addEventListener("click", () => select(b.dataset.cat)));
arrowNav(tabs, (b) => select(b.dataset.cat));
modeTabs.forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
arrowNav(modeTabs, (b) => setMode(b.dataset.mode));
[sizeCtl, liftCtl].forEach((el) => el.addEventListener("input", () => {
  if (mode === "face") drawFace();
  else if (camMod) camMod.setAdjust(adjustNow());
}));
renderSwatches();

let started = false;
new IntersectionObserver(([e]) => {
  if (!e.isIntersecting || started) return;
  started = true;                                        // load only when the demo comes within 300 px of the screen
  setMode("viewer");
  loadFace();                                            // the face mode is ready when the visitor switches to it
}, { rootMargin: "300px 0px" }).observe(mirror);
