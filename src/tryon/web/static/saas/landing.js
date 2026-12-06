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

// ── live preview: products placed on a tracked portrait, in the browser, by the category adapters ─────
const canvas = document.getElementById("mirror-canvas");
const mirror = document.getElementById("mirror");
const note = document.getElementById("mirror-note");
const swatches = document.getElementById("swatches");
const tabs = [...document.querySelectorAll(".tabs [data-cat]")];
const ctx = canvas.getContext("2d");

const SUN_CFG = { schema: "tryon.tracking/1", category: "sunglasses", anchor: "eyes", units: "m", pivot: [0, 0, 0], rotation: [0, 0, 0], scale: 1,
  offset: [0, 0, 0], occlusion: { head: true }, options: { tilt_deg: 4 } };
const PRODUCTS = {
  sunglasses: [
    { name: "Gold aviator", url: "/demo-models/SUN-DEMO-01.glb", sku: "SUN-DEMO-01" },
    { name: "Round tortoise", url: "/demo-models/SUN-DEMO-02.glb", sku: "SUN-DEMO-02" },
  ],
  headwear: [
    { name: "Six panel cap", url: "/demo-models/CAP-DEMO-01.glb", sku: "CAP-DEMO-01" },
    { name: "Bucket hat", url: "/demo-models/HAT-DEMO-01.glb", sku: "HAT-DEMO-01" },
  ],
  earrings: [
    { name: "Gold hoops", url: "/demo-models/EAR-DEMO-01.glb", sku: "EAR-DEMO-01" },
    { name: "Pearl drops", url: "/demo-models/EAR-DEMO-02.glb", sku: "EAR-DEMO-02" },
  ],
};
const NOTES = {
  sunglasses: "Tracked from 478 face points. Demo models; your own 3D models go here.",
  headwear: "Tracked. Demo models; your own 3D models go here.",
  earrings: "Estimated from the shape of the face. Demo models.",
};

const loadModel = (url) => fetch(url).then((r) => { if (!r.ok) throw new Error(url); return r.arrayBuffer(); }).then((b) => parseGLB(b, { decodeImage }));
let photo = null, tracking = null, manifest = null, cat = "sunglasses", pick = 0, token = 0;
const full = document.createElement("canvas");
const adapters = new Map();

async function adapterFor(c, p) {
  const key = p.url;
  if (adapters.has(key)) return adapters.get(key);
  let cfg = SUN_CFG;
  if (c !== "sunglasses") {
    if (!manifest) manifest = await fetch("/demo-models/manifest.json").then((r) => r.json());
    cfg = manifest.models.find((m) => m.sku === p.sku).tracking;
  }
  const a = createAdapter(c, { loadModel });
  await a.load(c === "earrings" ? { pair: p.url } : { main: p.url }, cfg);
  adapters.set(key, a);
  return a;
}

async function draw() {
  const my = ++token;
  const p = PRODUCTS[cat][pick];
  let a;
  try { a = await adapterFor(cat, p); } catch { note.textContent = "This demo model isn't installed on this server. Run the demo model script to add it."; return; }
  if (my !== token) return;
  // place the product on the whole photo (the tracking result is for the whole frame), then show the head and shoulders
  full.getContext("2d").drawImage(photo, 0, 0, full.width, full.height);
  compose(full.getContext("2d"), a.render({ pose: tracking.pose }, full.width, full.height, { ss: 2 }));
  const [x, y, w, h] = tracking.crop;
  ctx.drawImage(full, x, y, w, h, 0, 0, canvas.width, canvas.height);
}

function renderSwatches() {
  swatches.replaceChildren(...PRODUCTS[cat].map((p, i) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "button-sm"; b.textContent = p.name;
    b.setAttribute("aria-pressed", String(i === pick));
    b.addEventListener("click", () => { pick = i; renderSwatches(); draw(); });
    return b;
  }));
  note.textContent = NOTES[cat];
}

function select(c) {
  cat = c; pick = 0;
  tabs.forEach((b) => { const on = b.dataset.cat === c; b.setAttribute("aria-selected", String(on)); b.tabIndex = on ? 0 : -1; });
  renderSwatches();
  if (photo) draw();
}

tabs.forEach((b, i) => {
  b.addEventListener("click", () => select(b.dataset.cat));
  b.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    next.focus(); select(next.dataset.cat);
  });
});
renderSwatches();

let started = false;
new IntersectionObserver(([e]) => {
  if (!e.isIntersecting || started) return;
  started = true;                                        // load only when the preview comes near the screen
  const img = new Image();
  img.decoding = "async";
  img.src = "/static/saas/landing/photo-live.webp";
  Promise.all([img.decode().then(() => img), fetch("/static/saas/landing/photo-live.json").then((r) => r.json())]).then(([im, t]) => {
    photo = im; tracking = t;
    full.width = t.w; full.height = t.h;
    canvas.width = Math.round(t.crop[2]); canvas.height = Math.round(t.crop[3]);
    return draw();
  }).then(() => mirror.classList.add("ready"))
    .catch(() => { note.textContent = "The live preview couldn't load. Refresh the page to try again."; });
}, { rootMargin: "300px 0px" }).observe(canvas);
