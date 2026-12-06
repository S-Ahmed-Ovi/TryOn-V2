// TryOn retailer dashboard (single page, hash routes). Everything shown comes from the API; nothing is mocked.
import { api, session, h, toast, money, ago, bytes, copyBox, chip, busy, modelCanvas, withToken, loadGlb, drawModel } from "./core.js";
import { productsView, productView, assetsView, widgetView, integrationV2, analyticsView, categoryStats } from "./catalog_views.js";

const root = document.getElementById("root");
const ICONS = {
  overview: "M3 11l9-7 9 7v9a1 1 0 01-1 1h-5v-6H9v6H4a1 1 0 01-1-1z", products: "M4 7l8-4 8 4v10l-8 4-8-4zM4 7l8 4 8-4M12 11v10",
  assets: "M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10", widget: "M4 5h16v11H4zM8 21h8M12 16v5", integration: "M9 8l-5 4 5 4M15 8l5 4-5 4M13.500 5l-3 14",
  creator: "M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8zM18.5 14.5l.9 2.1 2.1.9-2.1.9-.9 2.1-.9-2.1-2.1-.9 2.1-.9zM5 15l.7 1.6 1.6.7-1.6.7L5 19.6l-.7-1.6-1.6-.7 1.6-.7z",
  billing: "M3 6h18v12H3zM3 10h18M7 15h4",
  analytics: "M4 20V10M10 20V4M16 20v-7M22 20H2", settings: "M12 8a4 4 0 100 8 4 4 0 000-8zM19 12l2-1-1-3-2 .5-1.500-1.500.5-2-3-1-1 2h-2l-1-2-3 1 .5 2L5 8.500 3 8 2 11l2 1v2l-2 1 1 3 2-.5L6.500 19l-.5 2 3 1 1-2h2l1 2 3-1-.5-2 1.500-1.500 2 .5 1-3-2-1z",
  admin: "M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6z",
};
const icon = (name) => h("svg:svg", { viewBox: "0 0 24 24", width: 18, height: 18, fill: "none", stroke: "currentColor", "stroke-width": 1.7, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, h("svg:path", { d: ICONS[name] || ICONS.overview }));
// The TryOn mark: a fitting-room arch (the same mark as the website and the favicon).
const logo = () => h("svg:svg", { viewBox: "0 0 32 32", width: 28, height: 28, "aria-hidden": "true" },
  h("svg:rect", { width: 32, height: 32, rx: 8, fill: "currentColor" }),
  h("svg:path", { d: "M10 25V14.5a6 6 0 0 1 12 0V25", fill: "none", stroke: "#e7c37a", "stroke-width": 2.6, "stroke-linecap": "round" }));

const NAV = [["overview", "Overview"], ["products", "Products"], ["assets", "3D assets"], ["creator", "3D creator"], ["widget", "Widget"],
  ["integration", "Website integration"], ["analytics", "Analytics"], ["billing", "AI & billing"], ["settings", "Settings"]];
const CATS = [["sunglasses", "Sunglasses & eyewear"], ["headwear", "Caps & hats"], ["earrings", "Earrings"], ["clothing", "Dresses & clothing"]];
const PUBLIC_ROUTES = new Set(["login", "register", "forgot", "reset", "verify"]);
const go = (route) => { location.hash = `#/${route}`; };
const hashParams = () => new URLSearchParams(location.hash.split("?")[1] || "");
const field = (label, input, help) => h("div", { class: "field" }, h("label", {}, label), input, help ? h("p", { class: "help" }, help) : null);
const isOwner = () => !!session.me && (session.me.tenant.role === "owner" || session.me.user.is_platform_admin);
const fmtMoney = (v, cur) => { try { return new Intl.NumberFormat("en-US", { style: "currency", currency: cur || "BDT" }).format(+v); } catch { return `${v} ${cur}`; } };

// ═══ router ═══════════════════════════════════════════════════════════════
async function route() {
  const name = (location.hash.replace(/^#\/?/, "") || "overview").split("?")[0];
  if (PUBLIC_ROUTES.has(name)) {
    if (session.token && (name === "login" || name === "register")) return go("overview");
    return renderAuth(name);
  }
  if (!session.token) return go("login");
  if (!session.me) {
    try { session.me = await api("/auth/me"); } catch { session.token = null; return go("login"); }
  }
  const views = { overview, products: productsView, product: productView, assets: assetsView, creator, widget: widgetView, integration, analytics: analyticsView, billing, settings, admin };
  const view = views[name] || overview;
  const page = h("div", { class: "page" });
  root.replaceChildren(shell(name === "product" ? "products" : name, page));
  document.title = `${(NAV.find((n) => n[0] === name) || ["", name === "product" ? "Product" : "Admin"])[1]} · TryOn`;
  try { await view(page); } catch (err) { page.replaceChildren(h("div", { class: "msg bad" }, err.message)); }
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);

function shell(active, page) {
  const me = session.me;
  const items = [...NAV, ...(me.user.is_platform_admin ? [["admin", "Platform admin"]] : [])];
  return h("div", { class: "app" },
    h("aside", { class: "rail" },
      h("a", { class: "wordmark", href: "#/overview" }, logo(), "TryOn"),
      h("nav", { class: "nav", "aria-label": "Dashboard" }, items.map(([key, label]) =>
        h("a", { href: `#/${key}`, ...(key === active ? { "aria-current": "page" } : {}) }, icon(key), label, key === "creator" ? h("span", { class: "soon" }, "Soon") : null))),
      h("div", { class: "rail-foot" }, h("strong", {}, me.tenant.name), h("span", { class: "mute mono" }, me.tenant.public_id), h("span", { class: "mute" }, me.user.email),
        h("button", { class: "link-btn", type: "button", onclick: () => { session.token = null; session.me = null; go("login"); } }, "Sign out"))),
    h("main", { class: "main" }, page));
}
const head = (title, sub, ...actions) => h("div", { class: "page-head" }, h("div", {}, h("h1", {}, title), sub ? h("p", { class: "mute" }, sub) : null), h("div", { class: "row wrap" }, ...actions));

// ═══ sign in / sign up / password reset / email confirmation ══════════════
// A slowly turning model of each category, taken from the platform's demo library.
const SHOWCASE = [["/demo-models/SUN-DEMO-01.glb", "Sunglasses"], ["/demo-models/CAP-DEMO-01.glb", "Caps & hats"],
  ["/demo-models/EAR-DEMO-02.glb", "Earrings"], ["/demo-models/DRS-DEMO-01.glb", "Dresses & clothing"]];
function showcase() {
  const canvas = h("canvas", { width: 640, height: 380, role: "img", "aria-label": "3D products of the four categories TryOn supports" });
  const label = h("span", { class: "showcase-label", "aria-live": "polite" }, SHOWCASE[0][1]);
  const dots = h("div", { class: "showcase-dots", "aria-hidden": "true" }, SHOWCASE.map((_, i) => h("i", { class: i ? "" : "on" })));
  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let idx = 0, model = null, t0 = performance.now(), swapAt = performance.now() + 3600;
  const load = (i) => loadGlb(SHOWCASE[i][0]).then((m) => { model = m; idx = i; label.textContent = SHOWCASE[i][1]; [...dots.children].forEach((d, k) => d.classList.toggle("on", k === i)); }).catch(() => {});
  load(0);
  SHOWCASE.slice(1).forEach(([u]) => loadGlb(u).catch(() => {}));
  const loop = (t) => {
    if (!canvas.isConnected) return;
    if (model) drawModel(canvas, model, reduce ? -28 : -40 + 40 * Math.sin((t - t0) / 1500), 10);
    if (!reduce && t > swapAt) { swapAt = t + 3600; load((idx + 1) % SHOWCASE.length); }
    setTimeout(() => requestAnimationFrame(loop), 40);
  };
  requestAnimationFrame(loop);
  return h("div", { class: "showcase" }, canvas, h("div", { class: "showcase-foot" }, label, dots));
}

function authShell(form, title) {
  root.replaceChildren(h("div", { class: "auth" },
    h("section", { class: "auth-art" },
      h("a", { class: "wordmark", href: "/" }, logo(), "TryOn"),
      h("div", {}, h("h1", {}, "Let shoppers try your products on before they buy."),
        h("p", { style: { marginTop: "14px" } }, "Sunglasses, caps and hats, earrings and clothing, on the shopper's own camera. Add your products and 3D models, then one script. TryOn handles tracking, rendering and analytics."),
        h("ul", { class: "auth-cats" }, CATS.map(([, l]) => h("li", {}, l)))),
      showcase()),
    h("section", { class: "auth-form" }, form)));
  document.title = `${title} · TryOn`;
}

function renderAuth(mode) {
  const err = h("div", { class: "msg bad", hidden: true });
  const ok = h("div", { class: "msg good", hidden: true });
  const show = (box, text) => { err.hidden = true; ok.hidden = true; box.textContent = text; box.hidden = false; };
  const f = (name, label, type = "text", extra = {}) => field(label, h("input", { type, name, required: true, autocomplete: extra.ac, minlength: extra.min, placeholder: extra.ph, maxlength: extra.max }), extra.help);
  const submit = (label) => h("button", { class: "btn primary", type: "submit" }, label);
  const token = hashParams().get("token") || "";

  if (mode === "verify") {
    const box = h("div", { class: "stack" }, h("h2", {}, "Confirming your email…"));
    authShell(box, "Confirm email");
    api("/auth/verify", { method: "POST", json: { token } })
      .then((r) => box.replaceChildren(h("h2", {}, "Email confirmed"), h("div", { class: "msg good" }, r.message), h("a", { class: "btn primary", href: session.token ? "#/overview" : "#/login" }, session.token ? "Go to the dashboard" : "Sign in")))
      .catch((ex) => box.replaceChildren(h("h2", {}, "Link not valid"), h("div", { class: "msg bad" }, ex.message), h("a", { class: "btn", href: "#/overview" }, "Go to the dashboard")));
    return;
  }

  if (mode === "forgot") {
    const form = h("form", { onsubmit: async (e) => {
      e.preventDefault();
      try { const r = await busy(form.querySelector("button[type=submit]"), () => api("/auth/forgot", { method: "POST", json: Object.fromEntries(new FormData(form)) }));
        show(ok, r.email_enabled === false ? `${r.message} If no email arrives, ask the platform administrator for a reset link.` : r.message); }
      catch (ex) { show(err, ex.message); }
    } }, h("h2", {}, "Reset your password"), h("p", { class: "mute" }, "Enter the email address of your account. We'll send you a link to choose a new password."),
    f("email", "Email", "email", { ac: "email" }), err, ok, submit("Send reset link"), h("p", { class: "mute" }, h("a", { href: "#/login" }, "Back to sign in")));
    return authShell(form, "Reset password");
  }

  if (mode === "reset") {
    const form = h("form", { onsubmit: async (e) => {
      e.preventDefault();
      const d = Object.fromEntries(new FormData(form));
      if (d.new_password !== d.confirm) return show(err, "The two passwords are not the same.");
      try { const r = await busy(form.querySelector("button[type=submit]"), () => api("/auth/reset", { method: "POST", json: { token, new_password: d.new_password } }));
        session.token = null; session.me = null; show(ok, r.message); form.querySelector("button[type=submit]").hidden = true; }
      catch (ex) { show(err, ex.message); }
    } }, h("h2", {}, "Choose a new password"),
    f("new_password", "New password", "password", { ac: "new-password", min: 10, help: "At least 10 characters. Signing in with the new password ends every other session." }),
    f("confirm", "Repeat the new password", "password", { ac: "new-password", min: 10 }), err, ok, submit("Save new password"), h("p", { class: "mute" }, h("a", { href: "#/login" }, "Sign in")));
    if (!token) show(err, "This page needs the link from the reset email.");
    return authShell(form, "New password");
  }

  const reg = mode === "register";
  const sells = h("fieldset", { class: "pick" }, h("legend", {}, "What do you sell?"),
    ...CATS.map(([k, l]) => h("label", {}, h("input", { type: "checkbox", name: "sells", value: k }), h("span", {}, l))));
  const terms = h("label", { class: "check" }, h("input", { type: "checkbox", name: "accept_terms", required: true }),
    h("span", {}, "I accept the ", h("a", { href: "/terms", target: "_blank", rel: "noopener" }, "terms"), " and the ", h("a", { href: "/privacy", target: "_blank", rel: "noopener" }, "privacy policy"), "."));
  const form = h("form", { onsubmit: async (e) => {
    e.preventDefault(); err.hidden = true;
    const fd = new FormData(form);
    const body = { email: fd.get("email"), password: fd.get("password") };
    if (reg) Object.assign(body, { company: fd.get("company"), name: fd.get("name") || "", sells: fd.getAll("sells"), accept_terms: fd.get("accept_terms") === "on" });
    try {
      const res = await busy(form.querySelector("button[type=submit]"), () => api(reg ? "/auth/register" : "/auth/login", { method: "POST", json: body }));
      session.token = res.token; session.me = { user: res.user, tenant: res.tenant };
      go("overview");
    } catch (ex) { show(err, ex.message); }
  } },
  h("h2", {}, reg ? "Create your retailer account" : "Welcome back"),
  h("p", { class: "mute" }, reg ? "Your own space for products, 3D models, widget settings and keys." : "Sign in to manage your virtual try-on."),
  reg ? f("company", "Store name", "text", { ph: "Your store name", max: 160 }) : null,
  reg ? field("Your name", h("input", { type: "text", name: "name", autocomplete: "name", maxlength: 160 })) : null,
  f("email", "Email", "email", { ac: "email", max: 255 }),
  f("password", "Password", "password", { ac: reg ? "new-password" : "current-password", min: reg ? 10 : undefined, help: reg ? "At least 10 characters." : null }),
  reg ? sells : null, reg ? terms : null,
  !reg ? h("p", { class: "mute", style: { marginTop: "-6px", fontSize: "14px" } }, h("a", { href: "#/forgot" }, "Forgot your password?")) : null,
  err,
  submit(reg ? "Create account" : "Sign in"),
  h("p", { class: "mute" }, reg ? "Already registered? " : "New to TryOn? ", h("a", { href: reg ? "#/login" : "#/register" }, reg ? "Sign in" : "Create an account")));
  authShell(form, reg ? "Create account" : "Sign in");
}

// ═══ overview ═════════════════════════════════════════════════════════════
async function overview(page) {
  const [o, st] = await Promise.all([api("/dashboard/overview"), api("/dashboard/status"), ]);
  const nextIdx = st.steps.findIndex((s) => !s.done);
  const target = { store: "integration", sync: "products", models: "assets", script: "integration", tryon: "integration" };
  const store = o.store;
  const verify = session.me.user.email_verified === false ? h("div", { class: "msg warn row wrap" }, h("span", { class: "grow" }, `Please confirm your email address (${session.me.user.email}). We sent you a link.`),
    h("button", { class: "link-btn", type: "button", onclick: async () => { try { const r = await api("/auth/verify/resend", { method: "POST" }); toast(r.message); } catch (ex) { toast(ex.message); } } }, "Send it again")) : null;
  page.replaceChildren(...[
    head(o.tenant.name, "Your virtual try-on at a glance."), verify,
    h("div", { class: "split" },
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Connected website"), h("p", { class: "hint" }, "Where your customers try on your products."))),
        store ? h("div", { class: "stack" },
          h("div", { class: "row wrap" }, h("strong", {}, store.store_name), chip(store.status === "connected" ? "Connected" : store.status === "error" ? "Connection problem" : "Not tested yet", store.status === "connected" ? "good" : store.status === "error" ? "bad" : "warn")),
          h("a", { href: store.store_url, target: "_blank", rel: "noopener" }, store.store_url),
          h("div", {}, h("div", { class: "mute", style: { fontSize: "13px", marginBottom: "4px" } }, "Tenant ID"), copyBox(o.tenant.public_id)),
          store.last_error ? h("div", { class: "msg bad" }, store.last_error) : null)
          : h("div", { class: "stack" }, h("p", { class: "mute" }, "No website is connected yet."), h("div", {}, h("a", { class: "btn primary", href: "#/integration" }, "Connect your website")),
            h("div", {}, h("div", { class: "mute", style: { fontSize: "13px", marginBottom: "4px" } }, "Tenant ID"), copyBox(o.tenant.public_id)))),
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Set-up")),
        h("div", { class: "steps" }, st.steps.map((s, i) => h("div", { class: `step ${s.done ? "done" : i === nextIdx ? "next" : ""}` },
          h("span", { class: "dot" }, s.done ? "✓" : String(i + 1)), h("span", { class: "t" }, s.label),
          s.done ? h("span") : h("a", { class: "btn small", href: `#/${target[s.key]}` }, i === nextIdx ? "Do this next" : "Open")))))),
    h("div", { class: "stats" },
      stat(o.counts.products, "Total products"), stat(o.counts.active_products, "Active products"), stat(o.counts.with_model, "With a 3D model"), stat(o.counts.sessions, "Try-on sessions")),
    categoryStats(o.counts),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Recent activity")),
      o.activity.length ? h("ul", { class: "feed" }, o.activity.map((a) => h("li", {}, h("span", {}, a.text), h("time", {}, ago(a.at))))) : h("p", { class: "mute" }, "Nothing yet. Connect your website and synchronise your products to get started."))].filter(Boolean));
}
const stat = (v, l) => h("div", { class: "stat" }, h("div", { class: "v" }, String(v)), h("div", { class: "l" }, l));

// Products, 3D assets and widget settings live in catalog_views.js.

// ═══ website integration ══════════════════════════════════════════════════
async function integration(page) {
  const [{ store }, info, status] = await Promise.all([api("/dashboard/store"), api("/dashboard/integration"), api("/dashboard/status")]);
  const test = h("div"), saveMsg = h("div");
  const name = h("input", { type: "text", value: store ? store.store_name : "", placeholder: "Your store name", required: true });
  const url = h("input", { type: "url", value: store ? store.store_url : "", placeholder: "http://localhost:3000", required: true });
  const path = h("input", { type: "text", value: store ? store.catalog_path : "/api/integration/products" });
  const token = h("input", { type: "password", autocomplete: "off", placeholder: store && store.has_token ? `Saved (${store.token_hint}). Leave empty to keep it.` : "Token your website expects" });
  const connect = h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault(); saveMsg.replaceChildren(); test.replaceChildren();
    try {
      const r = await busy(connect.querySelector("button[type=submit]"), () => api("/dashboard/store", { method: "PUT", json: { store_name: name.value, store_url: url.value, catalog_path: path.value || "/api/integration/products", sync_token: token.value || null } }));
      toast(`Saved. ${r.allowed_domain} is now an allowed domain.`); integration(page);
    } catch (ex) { saveMsg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  } },
  h("div", { class: "form-grid" }, field("Store name", name), field("Website address", url, "Where your customers shop"),
    field("Product feed path", path, "The address on your website that returns your products as JSON"), field("Integration token", token, "Sent as a Bearer token when TryOn reads your product feed")),
  saveMsg, h("div", { class: "row wrap" }, h("button", { class: "btn primary", type: "submit" }, store ? "Save connection" : "Connect website"),
    store ? h("button", { class: "btn", type: "button", onclick: (ev) => busy(ev.currentTarget, async () => {
      try { const r = await api("/dashboard/store/test", { method: "POST" }); test.replaceChildren(r.ok ? h("div", { class: "msg good" }, `Connection works. Found ${r.count} products${r.sample.length ? ` (for example ${r.sample.join(", ")})` : ""}.`) : h("div", { class: "msg bad" }, r.message)); }
      catch (ex) { test.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
    }) }, "Test connection") : null), test);

  const domainInput = h("input", { type: "text", placeholder: "shop.example.com or localhost:3000" });
  const domains = h("div", { class: "stack" },
    info.domains.length ? h("ul", {}, info.domains.map((d) => h("li", { class: "row", style: { padding: "8px 0", borderTop: "1px solid var(--line)" } }, h("span", { class: "mono grow" }, d.domain), chip("Allowed", "good"),
      h("button", { class: "link-btn", type: "button", onclick: async () => { try { await api(`/dashboard/domains/${d.id}`, { method: "DELETE" }); integration(page); } catch (ex) { toast(ex.message); } } }, "Remove")))) : h("p", { class: "mute" }, "No domains yet. Connecting your website adds its address automatically."),
    h("form", { class: "row", onsubmit: async (e) => { e.preventDefault(); try { await api("/dashboard/domains", { method: "POST", json: { domain: domainInput.value } }); integration(page); } catch (ex) { toast(ex.message); } } }, domainInput, h("button", { class: "btn", type: "submit" }, "Add domain")));

  const secretOut = h("div");
  const scriptStep = status.steps.find((s) => s.key === "script");
  page.replaceChildren(head("Website integration", "Connect your store (optional), allow your domains, then add one script to your website."),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "1. Connect your store's product feed (optional)"), h("p", { class: "hint" }, "TryOn can read your catalogue from your own website. Skip this if you create products in TryOn or push them with your secret key."))), connect),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "2. Allowed domains"), h("p", { class: "hint" }, "The try-on only opens on these websites."))), domains),
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "3. Install the script"), h("p", { class: "hint" }, "SDK 1.x, kept for stores that already use it. New integrations: use SDK 2 below.")),
      scriptStep.done ? chip(`Script detected · ${ago(status.sdk_last_seen_at)}`, "good") : chip("Script not detected yet", "warn")),
      copyBox(info.script_snippet, { multiline: true }),
      h("div", { class: "mute" }, "Then put this button on each product page. TryOn matches it to your product by product ID (SKU):"), copyBox(info.button_snippet, { multiline: true }),
      h("div", { class: "row wrap" }, h("button", { class: "btn small", type: "button", onclick: () => integration(page) }, "Check again"), h("span", { class: "mute", style: { fontSize: "13.5px" } }, "The script reports back the first time a page with it loads."))),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "4. Products"), h("p", { class: "hint" }, "Synchronise your catalogue, or create products by hand under Products."))), h("a", { class: "btn primary", href: "#/products" }, "Go to products")),
    ...integrationV2(info, () => integration(page)),
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "API keys"), h("p", { class: "hint" }, "The public key goes in your script and can only open try-on sessions. The secret key is for your own server (for example to push products) and must never appear in a web page."))),
      h("div", {}, h("div", { class: "mute", style: { fontSize: "13px", marginBottom: "4px" } }, "Public key"), copyBox(info.public_key)),
      h("div", {}, h("div", { class: "mute", style: { fontSize: "13px", marginBottom: "4px" } }, "Secret key"), h("div", { class: "row wrap" }, h("code", { class: "mono" }, `${info.secret_prefix}…  (shown once when created)`),
        h("button", { class: "btn small", type: "button", onclick: async () => { if (!confirm("Create a new secret key? The old one stops working immediately.")) return; try { const r = await api("/dashboard/integration/rotate-secret", { method: "POST" }); secretOut.replaceChildren(h("div", { class: "msg warn" }, "Copy it now. You will not see it again."), copyBox(r.secret_key)); } catch (ex) { toast(ex.message); } } }, "Create new secret key")), secretOut)));
}

// Analytics lives in catalog_views.js.

// ═══ 3D model creator (under construction) ════════════════════════════════
async function creator(page) {
  const step = (n, t, d) => h("li", {}, h("span", { class: "dot" }, String(n)), h("div", {}, h("strong", {}, t), h("p", { class: "mute" }, d)));
  page.replaceChildren(head("3D model creator", "Turn product photos into try-on-ready 3D models."),
    h("section", { class: "panel construction" },
      h("div", { class: "construction-badge" }, chip("Under construction", "warn")),
      h("h2", {}, "We are building this"),
      h("p", { class: "mute" }, "Soon you will be able to upload a few photos of a product and get a 3D model that is checked, sized and placed for try-on automatically. It isn't available yet."),
      h("ol", { class: "construction-steps" },
        step(1, "Upload photos", "Front, side and back pictures of the product on a plain background."),
        step(2, "TryOn builds the model", "A 3D model is generated, cleaned up and sized for its category."),
        step(3, "Check and publish", "Adjust the fit on the reference head or body, then offer it in your widget.")),
      h("div", { class: "drop disabled", "aria-disabled": "true" }, h("strong", {}, "Photo upload"), h("span", { class: "mute" }, "Available when the creator launches"))),
    h("section", { class: "panel stack" }, h("h2", {}, "Until then"),
      h("p", { class: "mute" }, "Upload a .glb or .gltf model you already have, or start with one of the platform's demo models (two sunglasses, a cap, a hat, earrings and garments)."),
      h("div", { class: "row wrap" }, h("a", { class: "btn primary", href: "#/assets" }, "Upload a 3D model"), h("a", { class: "btn", href: "#/assets" }, "Browse the demo models"))));
}

// ═══ AI recommendations & billing ═════════════════════════════════════════
async function billing(page) {
  const b = await api("/dashboard/billing");
  const ai = b.ai;
  const owner = isOwner();
  const q = hashParams();
  const banner = q.get("paid") ? h("div", { class: "msg good" }, q.get("message") || "Payment received.") : q.get("failed") ? h("div", { class: "msg bad" }, q.get("message") || "The payment did not go through.") : null;
  const p = ai.pricing;
  const priceText = `${fmtMoney(p.price_per_1000, p.currency)} per 1,000 recommendations, with ${p.free_per_month.toLocaleString()} free each month`;
  const msg = h("div");
  const save = async (btn, body) => {
    try { await busy(btn, () => api("/dashboard/ai", { method: "PUT", json: body })); toast("Saved."); billing(page); }
    catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  };
  const cap = h("input", { type: "number", min: 0, step: 100, value: ai.monthly_cap, style: { maxWidth: "160px" }, disabled: !owner });
  const expl = h("input", { type: "checkbox", disabled: !owner }); expl.checked = ai.explanations;
  const accept = h("input", { type: "checkbox", disabled: !owner });
  const u = ai.usage, est = ai.estimate;

  const aiPanel = h("section", { class: "panel stack" },
    h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "AI recommendations"),
      h("p", { class: "hint" }, "After a shopper tries a product on, the widget suggests your other products that suit their face shape or proportions, with a short reason.")),
      chip(ai.enabled ? (ai.cap_reached ? "On · paused (monthly cap reached)" : "On") : "Off", ai.enabled ? (ai.cap_reached ? "warn" : "good") : "")),
    ai.enabled
      ? h("div", { class: "stack" },
        h("div", { class: "stats" }, statBox(u.recommend.toLocaleString(), "Recommendations this month"), statBox(fmtMoney(est.so_far.amount, p.currency), "Charges so far"),
          statBox(fmtMoney(est.projected.amount, p.currency), "Projected for the month")),
        h("p", { class: "mute" }, `Price: ${priceText}. Switched on ${ai.enabled_at ? new Date(ai.enabled_at).toLocaleDateString() : ""}.`),
        field("Monthly cap", h("div", { class: "row wrap" }, cap, h("span", { class: "mute" }, "recommendations; when reached, recommendations pause until next month")),
          ai.cap_is_default ? "This is the default cap. Change it to suit your traffic." : null),
        h("label", { class: "check" }, expl, h("span", {}, ai.provider.writes_explanations ? `Let AI write the reasons (${ai.provider.label}). Only the face-shape or proportion label and product names are sent, never photos.`
          : "AI-written reasons are not available on this server yet; shoppers see clear rule-based reasons.")),
        msg,
        owner ? h("div", { class: "row wrap" },
          h("button", { class: "btn primary", type: "button", onclick: (e) => save(e.currentTarget, { enabled: true, explanations: expl.checked, monthly_cap: cap.value === "" ? null : +cap.value }) }, "Save"),
          h("button", { class: "btn danger", type: "button", onclick: (e) => { if (confirm("Switch AI recommendations off? They stop immediately; charges stop too.")) save(e.currentTarget, { enabled: false, explanations: expl.checked, monthly_cap: cap.value === "" ? null : +cap.value }); } }, "Switch off"))
          : h("p", { class: "mute" }, "Only the account owner can change this."))
      : h("div", { class: "stack" },
        h("p", {}, `Price: ${priceText}. You are billed monthly; you can set a cap and switch it off at any time.`),
        h("label", { class: "check" }, accept, h("span", {}, `I accept the price of ${priceText}.`)), msg,
        owner ? h("div", {}, h("button", { class: "btn primary", type: "button", onclick: (e) => save(e.currentTarget, { enabled: true, explanations: true, monthly_cap: null, accept_pricing: accept.checked }) }, "Switch on AI recommendations"))
          : h("p", { class: "mute" }, "Only the account owner can switch this on.")),
    ai.history.length > 1 ? h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Month", "Recommendations", "AI-written"].map((t, i) => h("th", { class: i ? "num" : "" }, t)))),
      h("tbody", {}, ai.history.map((r) => h("tr", {}, h("td", {}, r.period), h("td", { class: "num" }, r.recommend.toLocaleString()), h("td", { class: "num" }, r.ai_calls.toLocaleString())))))) : null);

  const payButtons = (inv) => inv.status !== "open" || !owner ? null : b.methods.length
    ? h("div", { class: "row wrap" }, b.methods.map((m) => h("button", { class: "btn small", type: "button", onclick: async (e) => {
      try { const r = await busy(e.currentTarget, () => api(`/dashboard/billing/invoices/${encodeURIComponent(inv.number)}/pay`, { method: "POST", json: { provider: m.key } })); location.href = r.redirect_url; }
      catch (ex) { toast(ex.message); }
    } }, `Pay with ${m.label.split(" (")[0]}`)))
    : h("span", { class: "mute" }, "Pay by transfer");
  const invoices = h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "Invoices"), h("p", { class: "hint" }, b.methods.length ? "Pay online, or contact us to pay another way." : b.manual_note))),
    b.invoices.length ? h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Invoice", "Month", "Amount", "Status", ""].map((t, i) => h("th", { class: i === 2 ? "num" : "" }, t)))),
      h("tbody", {}, b.invoices.map((inv) => h("tr", {}, h("td", {}, h("span", { class: "mono" }, inv.number), inv.lines[0] ? h("div", { class: "mute", style: { fontSize: "12.5px" } }, inv.lines[0].description) : null),
        h("td", {}, inv.period), h("td", { class: "num" }, fmtMoney(inv.amount, inv.currency)),
        h("td", {}, chip(inv.status === "paid" ? `Paid ${inv.paid_at ? new Date(inv.paid_at).toLocaleDateString() : ""}` : inv.status === "void" ? "Cancelled" : `Due ${inv.due_at ? new Date(inv.due_at).toLocaleDateString() : ""}`, inv.status === "paid" ? "good" : inv.status === "void" ? "" : "warn")),
        h("td", {}, payButtons(inv))))))) : h("p", { class: "mute" }, "No invoices yet. An invoice is made after each month in which you used AI recommendations beyond the free allowance."));

  const email = h("input", { type: "email", value: b.billing_email || "", placeholder: session.me.user.email, disabled: !owner });
  const contact = h("section", { class: "panel stack" }, h("h2", {}, "Billing contact"),
    field("Invoices are sent to", h("div", { class: "row wrap" }, email, owner ? h("button", { class: "btn", type: "button", onclick: async (e) => {
      try { await busy(e.currentTarget, () => api("/dashboard/billing", { method: "PUT", json: { billing_email: email.value } })); toast("Saved."); } catch (ex) { toast(ex.message); }
    } }, "Save") : null)));
  page.replaceChildren(...[head("AI & billing", "Optional AI recommendations, what they cost, and your invoices."), banner, aiPanel, invoices, contact].filter(Boolean));
}
const statBox = (v, l) => h("div", { class: "stat" }, h("div", { class: "v" }, String(v)), h("div", { class: "l" }, l));

// ═══ settings ═════════════════════════════════════════════════════════════
async function settings(page) {
  const s = await api("/dashboard/settings");
  const name = h("input", { type: "text", value: s.tenant.name, minlength: 2, maxlength: 160 });
  const msg = h("div");
  const sells = h("div", { class: "pick" }, ...CATS.map(([k, l]) => { const i = h("input", { type: "checkbox", value: k }); i.checked = s.tenant.sells.includes(k); return h("label", {}, i, h("span", {}, l)); }));
  const row = (k, v) => h("div", { class: "row", style: { padding: "9px 0", borderTop: "1px solid var(--line)" } }, h("span", { class: "mute", style: { width: "150px" } }, k), v);
  const pwMsg = h("div");
  const cur = h("input", { type: "password", autocomplete: "current-password" });
  const nw = h("input", { type: "password", autocomplete: "new-password", minlength: 10 });
  const verified = session.me.user.email_verified !== false;
  page.replaceChildren(head("Settings"),
    h("section", { class: "panel stack" }, h("h2", {}, "Your retailer account"),
      field("Store name", name),
      field("What you sell", sells, "Used to suggest the right setup steps. You can still add products of any category."),
      msg, h("div", {}, h("button", { class: "btn primary", type: "button", onclick: async (e) => {
        try {
          const r = await busy(e.currentTarget, () => api("/dashboard/settings", { method: "PUT", json: { name: name.value, sells: [...sells.querySelectorAll("input:checked")].map((i) => i.value) } }));
          session.me.tenant.name = r.tenant.name; msg.replaceChildren(h("div", { class: "msg good" }, "Saved."));
        } catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
      } }, "Save"))),
    h("section", { class: "panel stack" }, h("h2", {}, "Sign-in and security"),
      row("Email", h("span", { class: "row wrap" }, s.user.email, verified ? chip("Confirmed", "good") : chip("Not confirmed", "warn"),
        verified ? null : h("button", { class: "link-btn", type: "button", onclick: async () => { try { const r = await api("/auth/verify/resend", { method: "POST" }); toast(r.message); } catch (ex) { toast(ex.message); } } }, "Send the link again"))),
      h("div", { class: "form-grid" }, field("Current password", cur), field("New password", nw, "At least 10 characters.")), pwMsg,
      h("div", { class: "row wrap" },
        h("button", { class: "btn", type: "button", onclick: async (e) => {
          try { const r = await busy(e.currentTarget, () => api("/auth/password", { method: "POST", json: { current_password: cur.value, new_password: nw.value } }));
            session.token = r.token; cur.value = ""; nw.value = ""; pwMsg.replaceChildren(h("div", { class: "msg good" }, "Password changed. You were signed out on your other devices.")); }
          catch (ex) { pwMsg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
        } }, "Change password"),
        h("button", { class: "btn danger", type: "button", onclick: async () => {
          if (!confirm("Sign out on every device, including this one?")) return;
          try { await api("/auth/logout-all", { method: "POST" }); } catch { /* signed out anyway */ }
          session.token = null; session.me = null; go("login");
        } }, "Sign out everywhere"))),
    h("section", { class: "panel" }, h("h2", { style: { marginBottom: "10px" } }, "Details"),
      row("Tenant ID", h("span", { class: "mono" }, s.tenant.public_id)), row("Slug", h("span", { class: "mono" }, s.tenant.slug)), row("Status", chip(s.tenant.status, s.tenant.status === "active" ? "good" : "bad")),
      row("Created", h("span", {}, new Date(s.tenant.created_at).toLocaleDateString())), row("Signed in as", h("span", {}, `${s.user.email} (${s.user.role})`))));
}

// ═══ platform admin ═══════════════════════════════════════════════════════
async function admin(page) {
  const [a, bill] = await Promise.all([api("/admin/overview"), api("/admin/billing")]);
  const out = h("div");
  const resetEmail = h("input", { type: "email", placeholder: "merchant@example.com" });
  const resetOut = h("div");
  const audit = h("div", {}, h("button", { class: "btn small", type: "button", onclick: async (e) => {
    try {
      const r = await busy(e.currentTarget, () => api("/admin/audit?limit=100"));
      audit.replaceChildren(h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["When", "Action", "Store", "User", "IP"].map((t) => h("th", {}, t)))),
        h("tbody", {}, r.items.map((x) => h("tr", {}, h("td", { class: "mute" }, ago(x.at)), h("td", { class: "mono" }, x.action), h("td", {}, x.tenant), h("td", {}, x.user), h("td", { class: "mono mute" }, x.ip)))))));
    } catch (ex) { toast(ex.message); }
  } }, "Show the latest 100"));
  const pr = bill.pricing;
  page.replaceChildren(head("Platform admin", "All retailers on this TryOn installation."),
    h("div", { class: "stats" }, stat(a.totals.tenants, "Tenants"), stat(a.totals.users, "Users"), stat(a.totals.products, "Products"), stat(a.totals.models, "3D models"), stat(a.totals.sessions, "Try-on sessions")),
    h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Tenant", "Website", "Products", "3D models", "Sessions", "AI", "Last sync", "Status"].map((t) => h("th", {}, t)))),
      h("tbody", {}, a.tenants.map((t) => h("tr", {}, h("td", {}, h("div", { class: "n", style: { fontWeight: 600 } }, t.name), h("div", { class: "mono mute" }, t.public_id)), h("td", {}, t.store_url || h("span", { class: "mute" }, "not connected")),
        h("td", { class: "num" }, t.products), h("td", { class: "num" }, t.models), h("td", { class: "num" }, t.sessions), h("td", {}, t.ai_enabled ? chip("On", "good") : h("span", { class: "mute" }, "off")), h("td", { class: "mute" }, ago(t.last_synced_at)),
        h("td", {}, h("div", { class: "row" }, chip(t.status, t.status === "active" ? "good" : "bad"), h("button", { class: "link-btn", type: "button", onclick: async () => { try { await api(`/admin/tenants/${t.id}`, { method: "PATCH", json: { status: t.status === "active" ? "suspended" : "active" } }); admin(page); } catch (ex) { toast(ex.message); } } }, t.status === "active" ? "Suspend" : "Activate")))))))),
    h("section", { class: "panel stack" }, h("h2", {}, "Server configuration"),
      h("ul", { class: "checks" },
        h("li", {}, chip(bill.ai.configured || bill.ai.provider === "none" ? "OK" : "Check", bill.ai.configured || bill.ai.provider === "none" ? "good" : "warn"), ` AI provider: ${bill.ai.label}${bill.ai.model ? ` (${bill.ai.model})` : ""}`,
          " ", h("button", { class: "link-btn", type: "button", onclick: async (e) => { try { const r = await busy(e.currentTarget, () => api("/admin/ai/test", { method: "POST" })); toast(r.message); } catch (ex) { toast(ex.message); } } }, "Test")),
        h("li", {}, chip("Price", ""), ` ${fmtMoney(pr.price_per_1000, pr.currency)} per 1,000 recommendations, ${pr.free_per_month} free per month, default cap ${pr.default_monthly_cap.toLocaleString()}`),
        ...bill.gateways.map((g) => h("li", {}, chip(g.configured ? "Ready" : "Not set up", g.configured ? "good" : ""), ` ${g.label}`)),
        h("li", {}, chip(bill.email.configured ? "Ready" : "Not set up", bill.email.configured ? "good" : "warn"), " Email (password reset, confirmation)"))),
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, `AI usage · ${bill.period}`), h("p", { class: "hint" }, "Invoices are made for a month after it ends."))),
      bill.usage.length ? h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Store", "Recommendations", "AI-written", "Tokens in / out"].map((t, i) => h("th", { class: i ? "num" : "" }, t)))),
        h("tbody", {}, bill.usage.map((u) => h("tr", {}, h("td", {}, u.tenant), h("td", { class: "num" }, u.requests.toLocaleString()), h("td", { class: "num" }, u.ai_calls.toLocaleString()), h("td", { class: "num" }, `${u.tokens_in.toLocaleString()} / ${u.tokens_out.toLocaleString()}`)))))) : h("p", { class: "mute" }, "No AI usage this month."),
      h("div", { class: "row wrap" }, h("button", { class: "btn", type: "button", onclick: async (e) => {
        try { const r = await busy(e.currentTarget, () => api("/admin/billing/generate", { method: "POST", json: { period: bill.previous_period } })); out.replaceChildren(h("div", { class: "msg good" }, `${r.invoices.length} invoice(s) for ${r.period}; ${r.nothing_owed} store(s) owe nothing.`)); }
        catch (ex) { out.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
      } }, `Make invoices for ${bill.previous_period}`)), out,
      bill.invoices.length ? h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Invoice", "Store", "Amount", "Status", ""].map((t, i) => h("th", { class: i === 2 ? "num" : "" }, t)))),
        h("tbody", {}, bill.invoices.map((inv) => h("tr", {}, h("td", { class: "mono" }, inv.number), h("td", {}, inv.tenant), h("td", { class: "num" }, fmtMoney(inv.amount, inv.currency)),
          h("td", {}, chip(inv.status, inv.status === "paid" ? "good" : inv.status === "open" ? "warn" : "")),
          h("td", {}, inv.status === "open" ? h("div", { class: "row" },
            h("button", { class: "link-btn", type: "button", onclick: async () => { const note = prompt("Payment reference (bank transfer, bKash number…)", ""); if (note === null) return; try { await api(`/admin/invoices/${inv.id}`, { method: "POST", json: { action: "paid", note } }); admin(page); } catch (ex) { toast(ex.message); } } }, "Mark paid"),
            h("button", { class: "link-btn", type: "button", onclick: async () => { if (!confirm(`Cancel ${inv.number}?`)) return; try { await api(`/admin/invoices/${inv.id}`, { method: "POST", json: { action: "void" } }); admin(page); } catch (ex) { toast(ex.message); } } }, "Cancel")) : null)))))) : null),
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "Password reset link"), h("p", { class: "hint" }, "For a merchant who can't receive email. The link works once, for one hour."))),
      h("div", { class: "row wrap" }, resetEmail, h("button", { class: "btn", type: "button", onclick: async (e) => {
        try { const r = await busy(e.currentTarget, () => api("/admin/users/reset-link", { method: "POST", json: { email: resetEmail.value } })); resetOut.replaceChildren(copyBox(r.link)); }
        catch (ex) { resetOut.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
      } }, "Create link")), resetOut),
    h("section", { class: "panel stack" }, h("h2", {}, "Security log"), audit));
}

route();
