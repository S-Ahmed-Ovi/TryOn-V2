// TryOn platform admin console (/admin). Loaded only after boot.js confirmed a platform administrator. Hash routes; each
// page's code is loaded when it is opened. Every action uses in-page dialogs and is written to the security log.
import { api, session, h } from "../core.js";
import { icon, logo } from "../shell.js";
import { debounce, skeleton } from "../widgets.js";

const root = document.getElementById("root");
const PAGES = [
  ["Platform", [["overview", "Overview", "home", () => import("./overview.js")], ["stores", "Stores", "integration", () => import("./stores.js")],
    ["users", "Users", "team", () => import("./users.js")], ["leads", "Contact requests", "shoppers", () => import("./leads.js")]]],
  ["Money", [["plans", "Plans and usage", "analytics", () => import("./plans.js")], ["catalog", "Plan catalogue", "billing", () => import("./catalog.js")],
    ["billing", "Billing", "billing", () => import("./billing.js")]]],
  ["Operations", [["setup", "Server setup", "settings", () => import("./setup.js")], ["system", "System", "settings", () => import("./system.js")],
    ["messages", "Messages to stores", "external", () => import("./messages.js")], ["audit", "Security log", "admin", () => import("./audit.js")]]],
];
const STORE = () => import("./store.js");

export const go = (r) => { location.hash = `#/${r}`; };
export const params = () => new URLSearchParams(location.hash.split("?")[1] || "");
export const head = (title, sub, ...actions) => h("div", { class: "page-head" }, h("div", {}, h("h1", {}, title), sub ? h("p", { class: "mute" }, sub) : null),
  h("div", { class: "row wrap" }, ...actions));

let seq = 0;
async function route() {
  const my = ++seq;
  const path = (location.hash.replace(/^#\/?/, "") || "overview").split("?")[0];
  const [name, arg] = path.split("/");
  let found = null;
  for (const [, items] of PAGES) for (const it of items) if (it[0] === name) found = it;
  const load = name === "stores" && arg ? STORE : (found || PAGES[0][1][0])[3];
  const active = found ? found[0] : "overview";
  const page = h("div", { class: "page" });
  const main = shell(name === "stores" ? "stores" : active, page);
  root.replaceChildren(main);
  page.replaceWith(skeleton());
  document.title = `${found ? found[1] : "Store"} · TryOn platform admin`;
  stopTimers();
  try {
    const mod = await load();
    if (my !== seq) return;
    main.querySelector('[aria-busy="true"]').replaceWith(page);
    await mod.default(page, arg);
  } catch (err) {
    if (my !== seq) return;
    const b = main.querySelector('[aria-busy="true"]');
    if (b) b.replaceWith(page);
    page.replaceChildren(h("div", { class: "msg bad" }, err.message || "This page could not be loaded."));
  }
  window.scrollTo(0, 0);
}

// pages that refresh themselves (System) register a timer here; it stops when another page opens
const timers = new Set();
export function every(ms, fn) {
  const tick = () => { if (document.visibilityState === "visible") fn(); };
  const id = setInterval(tick, ms);
  timers.add(id);
  return id;
}
function stopTimers() { timers.forEach(clearInterval); timers.clear(); }

function shell(active, page) {
  const me = session.me;
  return h("div", { class: "app" },
    h("aside", { class: "rail" },
      h("a", { class: "wordmark", href: "#/overview" }, logo(), "TryOn", h("span", { class: "badge-admin" }, "Admin")),
      h("nav", { class: "nav", "aria-label": "Platform admin" }, PAGES.flatMap(([g, items]) => [h("div", { class: "nav-group" }, g),
        ...items.map(([key, label, ic]) => h("a", { href: `#/${key}`, ...(key === active ? { "aria-current": "page" } : {}) }, icon(ic), label))]),
      // 3.2.1: only an admin who is also a member of a store has a workspace to switch to
      ...(me.tenant ? [h("div", { class: "nav-group" }, "Your store"), h("a", { href: "/app#/home" }, icon("external"), me.tenant.name)] : [])),
      h("div", { class: "rail-foot" }, h("strong", {}, "Platform admin"), h("span", { class: "mute" }, me.user.email),
        h("button", { class: "link-btn", type: "button", onclick: () => { session.token = null; location.href = "/app#/login"; } }, "Sign out"))),
    h("main", { class: "main" }, h("div", { class: "topbar" }, search()), page));
}

// ═══ global search: stores, users, SKUs ═══════════════════════════════════
function search() {
  const input = h("input", { type: "search", placeholder: "Search stores, people, SKUs…", "aria-label": "Search", autocomplete: "off" });
  const pop = h("div", { class: "search-pop", hidden: true, role: "listbox" });
  const box = h("div", { class: "search" }, h("svg:svg", { viewBox: "0 0 24 24", width: 16, height: 16, fill: "none", stroke: "currentColor", "stroke-width": 2, "aria-hidden": "true" },
    h("svg:circle", { cx: 11, cy: 11, r: 7 }), h("svg:path", { d: "M20 20l-3.5-3.5" })), input, h("kbd", {}, "/"), pop);
  const run = debounce(async () => {
    const q = input.value.trim();
    if (q.length < 2) { pop.hidden = true; return; }
    try {
      const r = await api(`/admin/console/search?q=${encodeURIComponent(q)}`);
      const sec = (title, items, make) => (items.length ? [h("h4", {}, title), ...items.map(make)] : []);
      const out = [
        ...sec("Stores", r.stores, (s) => h("a", { href: `#/stores/${s.id}` }, h("strong", {}, s.name), h("span", { class: "sub" }, `${s.public_id}${s.status !== "active" ? " · suspended" : ""}`))),
        ...sec("People", r.users, (u) => h("a", { href: `#/users?q=${encodeURIComponent(u.email)}` }, h("strong", {}, u.email), h("span", { class: "sub" }, u.name || ""))),
        ...sec("Products", r.products, (p) => h("a", { href: `#/stores/${p.store_id}` }, h("span", { class: "mono" }, p.sku), h("span", {}, p.name), h("span", { class: "sub" }, p.store))),
      ];
      pop.replaceChildren(...(out.length ? out : [h("p", { class: "mute", style: { padding: "10px" } }, "Nothing found.")]));
      pop.hidden = false;
    } catch { pop.hidden = true; }
  }, 200);
  input.addEventListener("input", run);
  input.addEventListener("keydown", (e) => {
    const links = [...pop.querySelectorAll("a")];
    const i = links.findIndex((a) => a.classList.contains("on"));
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      links.forEach((a) => a.classList.remove("on"));
      const next = links[(i + (e.key === "ArrowDown" ? 1 : -1) + links.length) % links.length];
      if (next) next.classList.add("on");
    } else if (e.key === "Enter" && i >= 0) { e.preventDefault(); links[i].click(); }
    else if (e.key === "Escape") { pop.hidden = true; input.blur(); }
  });
  pop.addEventListener("click", () => { pop.hidden = true; input.value = ""; });
  document.addEventListener("click", (e) => { if (!box.contains(e.target)) pop.hidden = true; });
  return box;
}
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); const s = document.querySelector(".search input"); if (s) s.focus(); }
});

export function start() {
  window.addEventListener("hashchange", route);
  route();
}
