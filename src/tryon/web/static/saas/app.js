// TryOn merchant workspace (single page, hash routes). 3.1: a small shell; each page's code is loaded only when it is
// opened. Everything shown comes from the API; nothing is mocked. Platform administration lives in /admin (separate code).
import { api, session, h } from "./core.js";
import { go, icon, logo } from "./shell.js";
import { skeleton } from "./widgets.js";

const root = document.getElementById("root");
const PUBLIC_ROUTES = new Set(["login", "register", "forgot", "reset"]);

// [route, label, loader] in sidebar groups
const GROUPS = [
  ["Workspace", [["home", "Home", () => import("./pages/home.js")], ["shoppers", "Shoppers", () => import("./pages/shoppers.js")],
    ["analytics", "Analytics", () => import("./catalog_views.js").then((m) => ({ default: m.analyticsView }))]]],
  ["Catalogue", [["products", "Products", () => import("./catalog_views.js").then((m) => ({ default: m.productsView }))],
    ["assets", "3D models", () => import("./catalog_views.js").then((m) => ({ default: m.assetsView }))],
    ["creator", "3D creator", () => import("./pages/creator.js")]]],
  ["Storefront", [["widget", "Widget settings", () => import("./catalog_views.js").then((m) => ({ default: m.widgetView }))],
    ["integration", "Install", () => import("./pages/integration.js")]]],
  ["Account", [["team", "Team", () => import("./pages/team.js")], ["billing", "AI & billing", () => import("./pages/billing.js")],
    ["settings", "Settings", () => import("./pages/settings.js")]]],
];
const HIDDEN = { product: ["products", "Product", () => import("./catalog_views.js").then((m) => ({ default: m.productView }))] };
const ALIASES = { overview: "home" };                       // 3.0 links
const ICON_OF = { home: "home", shoppers: "shoppers", analytics: "analytics", products: "products", assets: "assets", creator: "creator",
  widget: "widget", integration: "integration", team: "team", billing: "billing", settings: "settings" };

function find(name) {
  for (const [, items] of GROUPS) for (const it of items) if (it[0] === name) return { active: it[0], label: it[1], load: it[2] };
  if (HIDDEN[name]) return { active: HIDDEN[name][0], label: HIDDEN[name][1], load: HIDDEN[name][2] };
  return null;
}

// ═══ router ═══════════════════════════════════════════════════════════════
let seq = 0;
async function route() {
  const my = ++seq;
  let name = (location.hash.replace(/^#\/?/, "") || "home").split("?")[0];
  name = ALIASES[name] || name;
  if (PUBLIC_ROUTES.has(name)) {
    if (session.token && (name === "login" || name === "register")) return go("home");
    const { renderAuth } = await import("./pages/auth.js");
    return renderAuth(name);
  }
  if (!session.token) return go("login");
  if (!session.me) {
    try { session.me = await api("/auth/me"); } catch { session.token = null; return go("login"); }
  }
  if (session.me.platform) { location.href = "/admin"; return; }      // 3.2.1: an admin session has no store pages
  const target = find(name) || find("home");
  const page = h("div", { class: "page" });
  const main = shell(target.active, page);
  root.replaceChildren(main);
  page.replaceWith(skeleton());                             // same layout as the page: no jump when it arrives
  document.title = `${target.label} · ${session.me.tenant.name} · TryOn`;
  try {
    const mod = await target.load();
    if (my !== seq) return;                                 // the merchant already clicked elsewhere
    const holder = main.querySelector('[aria-busy="true"]');
    if (holder) holder.replaceWith(page);
    await mod.default(page);
  } catch (err) {
    if (my !== seq) return;
    const holder = main.querySelector('[aria-busy="true"]');
    if (holder) holder.replaceWith(page);
    page.replaceChildren(h("div", { class: "msg bad" }, err.message || "This page could not be loaded."));
  }
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);

function shell(active, page) {
  const me = session.me;
  const viewAs = me.view_as ? h("div", { class: "banner view-as", role: "status" },
    h("strong", {}, "Read-only view"), h("span", { class: "grow" }, `You are looking at ${me.tenant.name} as the platform admin. Changes are not possible.`),
    h("button", { class: "btn small", type: "button", onclick: () => { session.token = sessionStorage.getItem("tryon_admin_token") || null; sessionStorage.removeItem("tryon_admin_token"); session.me = null; location.href = "/admin"; } }, "Back to the admin console")) : null;
  return h("div", { class: "app" },
    h("aside", { class: "rail" },
      h("a", { class: "wordmark", href: "#/home" }, logo(), "TryOn"),
      h("nav", { class: "nav", "aria-label": "Workspace" }, GROUPS.flatMap(([group, items]) => [h("div", { class: "nav-group" }, group),
        ...items.map(([key, label]) => h("a", { href: `#/${key}`, ...(key === active ? { "aria-current": "page" } : {}) }, icon(ICON_OF[key]), label,
          key === "creator" ? h("span", { class: "soon" }, "Soon") : null))]),
      me.user.is_platform_admin && !me.view_as ? [h("div", { class: "nav-group" }, "Platform"), h("a", { href: "/admin" }, icon("admin"), "Platform admin", h("span", { class: "count" }, "↗"))] : null),
      h("div", { class: "rail-foot" }, h("strong", {}, me.tenant.name), h("span", { class: "mute mono" }, me.tenant.public_id), h("span", { class: "mute" }, me.user.email),
        me.view_as ? null : h("button", { class: "link-btn", type: "button", onclick: () => { session.token = null; session.me = null; go("login"); } }, "Sign out"))),
    h("main", { class: "main" }, viewAs, storeStatus(me), announcement(me), page));
}

// 3.2.1: a new store waits for approval; a store that was not approved / is suspended sees why (when an admin looks)
function storeStatus(me) {
  const st = me.tenant && me.tenant.status;
  if (st === "pending") return h("div", { class: "banner warn", role: "status" }, h("strong", {}, "Waiting for approval."),
    h("span", { class: "grow" }, "Set up your products and website now. The try-on appears on your website as soon as TryOn approves your store, usually within one working day."));
  if (st === "rejected" || st === "suspended") return h("div", { class: "banner bad", role: "status" }, h("strong", {}, st === "rejected" ? "Not approved." : "Suspended."),
    h("span", { class: "grow" }, me.tenant.status_reason || "Contact TryOn support."));
  return null;
}

// 3.2: the platform admin's message to every merchant (closable; it stays closed for this message in this browser)
function announcement(me) {
  const a = me.announcement;
  if (!a) return null;
  let closed = "";
  try { closed = localStorage.getItem("tryon_announcement_closed") || ""; } catch { /* storage blocked */ }
  if (closed === String(a.id)) return null;
  const box = h("div", { class: `banner ${a.level === "warning" ? "warn" : "info"}`, role: "status" }, h("span", { class: "grow" }, a.message),
    h("button", { class: "link-btn", type: "button", "aria-label": "Close the message", onclick: () => {
      try { localStorage.setItem("tryon_announcement_closed", String(a.id)); } catch { /* storage blocked */ }
      box.remove();
    } }, "Close"));
  return box;
}

route();
