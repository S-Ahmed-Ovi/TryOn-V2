// TryOn retailer dashboard (single page, hash routes). Everything shown comes from the API; nothing is mocked.
import { api, session, h, toast, money, ago, bytes, copyBox, chip, busy, modelCanvas, withToken } from "./core.js";

const root = document.getElementById("root");
const ICONS = {
  overview: "M3 11l9-7 9 7v9a1 1 0 01-1 1h-5v-6H9v6H4a1 1 0 01-1-1z", products: "M4 7l8-4 8 4v10l-8 4-8-4zM4 7l8 4 8-4M12 11v10",
  assets: "M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10", widget: "M4 5h16v11H4zM8 21h8M12 16v5", integration: "M9 8l-5 4 5 4M15 8l5 4-5 4M13.500 5l-3 14",
  analytics: "M4 20V10M10 20V4M16 20v-7M22 20H2", settings: "M12 8a4 4 0 100 8 4 4 0 000-8zM19 12l2-1-1-3-2 .5-1.500-1.500.5-2-3-1-1 2h-2l-1-2-3 1 .5 2L5 8.500 3 8 2 11l2 1v2l-2 1 1 3 2-.5L6.500 19l-.5 2 3 1 1-2h2l1 2 3-1-.5-2 1.500-1.500 2 .5 1-3-2-1z",
  admin: "M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6z",
};
const icon = (name) => h("svg:svg", { viewBox: "0 0 24 24", width: 18, height: 18, fill: "none", stroke: "currentColor", "stroke-width": 1.7, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, h("svg:path", { d: ICONS[name] || ICONS.overview }));
const glassesLogo = () => h("svg:svg", { viewBox: "0 0 32 32", width: 28, height: 28, "aria-hidden": "true" },
  h("svg:path", { d: "M3 13h26M5 13c.5 6 3.500 9.500 7 9.500s4.500-3 5-6.500c.3-1.800 1-2.500 1.500-2.500s1.200.7 1.500 2.500c.5 3.500 1.500 6.500 5 6.500s6.500-3.500 7-9.500", fill: "none", stroke: "currentColor", "stroke-width": 2.200, "stroke-linecap": "round", transform: "translate(-1 -1)" }));

const NAV = [["overview", "Overview"], ["products", "Products"], ["assets", "3D assets"], ["widget", "Widget"], ["integration", "Website integration"], ["analytics", "Analytics"], ["settings", "Settings"]];
const go = (route) => { location.hash = `#/${route}`; };
const field = (label, input, help) => h("div", { class: "field" }, h("label", {}, label), input, help ? h("p", { class: "help" }, help) : null);

// ═══ router ═══════════════════════════════════════════════════════════════
async function route() {
  const name = (location.hash.replace(/^#\/?/, "") || "overview").split("?")[0];
  if (name === "login" || name === "register") { if (session.token) return go("overview"); return renderAuth(name); }
  if (!session.token) return go("login");
  if (!session.me) {
    try { session.me = await api("/auth/me"); } catch { session.token = null; return go("login"); }
  }
  const views = { overview, products, assets, widget, integration, analytics, settings, admin };
  const view = views[name] || overview;
  const page = h("div", { class: "page" });
  root.replaceChildren(shell(name, page));
  document.title = `${(NAV.find((n) => n[0] === name) || ["", "Admin"])[1]} · TryOn`;
  try { await view(page); } catch (err) { page.replaceChildren(h("div", { class: "msg bad" }, err.message)); }
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);

function shell(active, page) {
  const me = session.me;
  const items = [...NAV, ...(me.user.is_platform_admin ? [["admin", "Platform admin"]] : [])];
  return h("div", { class: "app" },
    h("aside", { class: "rail" },
      h("a", { class: "wordmark", href: "#/overview" }, glassesLogo(), "TryOn"),
      h("nav", { class: "nav", "aria-label": "Dashboard" }, items.map(([key, label]) =>
        h("a", { href: `#/${key}`, ...(key === active ? { "aria-current": "page" } : {}) }, icon(key), label))),
      h("div", { class: "rail-foot" }, h("strong", {}, me.tenant.name), h("span", { class: "mute mono" }, me.tenant.public_id), h("span", { class: "mute" }, me.user.email),
        h("button", { class: "link-btn", type: "button", onclick: () => { session.token = null; session.me = null; go("login"); } }, "Sign out"))),
    h("main", { class: "main" }, page));
}
const head = (title, sub, ...actions) => h("div", { class: "page-head" }, h("div", {}, h("h1", {}, title), sub ? h("p", { class: "mute" }, sub) : null), h("div", { class: "row wrap" }, ...actions));

// ═══ sign in / sign up ════════════════════════════════════════════════════
function renderAuth(mode) {
  const reg = mode === "register";
  const err = h("div", { class: "msg bad", hidden: true });
  const f = (name, label, type = "text", extra = {}) => field(label, h("input", { type, name, required: true, autocomplete: extra.ac, minlength: extra.min, placeholder: extra.ph }));
  const form = h("form", { onsubmit: async (e) => {
    e.preventDefault(); err.hidden = true;
    const body = Object.fromEntries(new FormData(form));
    const btn = form.querySelector("button[type=submit]");
    try {
      const res = await busy(btn, () => api(reg ? "/auth/register" : "/auth/login", { method: "POST", json: body }));
      session.token = res.token; session.me = { user: res.user, tenant: res.tenant };
      go("overview");
    } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  } },
  h("h2", {}, reg ? "Create your retailer account" : "Welcome back"),
  h("p", { class: "mute" }, reg ? "Each retailer gets its own tenant: its own products, 3D models, widget settings and keys." : "Sign in to manage your virtual try-on."),
  reg ? f("company", "Store name", "text", { ph: "Your store name" }) : null,
  reg ? f("name", "Your name", "text", { ac: "name" }) : null,
  f("email", "Email", "email", { ac: "email" }),
  f("password", "Password", "password", { ac: reg ? "new-password" : "current-password", min: reg ? 8 : undefined }),
  err,
  h("button", { class: "btn primary", type: "submit" }, reg ? "Create account" : "Sign in"),
  h("p", { class: "mute" }, reg ? "Already registered? " : "New to TryOn? ", h("a", { href: reg ? "#/login" : "#/register" }, reg ? "Sign in" : "Create an account")));
  root.replaceChildren(h("div", { class: "auth" },
    h("section", { class: "auth-art" },
      h("a", { class: "wordmark", href: "/" }, glassesLogo(), "TryOn"),
      h("div", {}, h("h1", {}, "Let shoppers wear your sunglasses before they buy."), h("p", { style: { marginTop: "14px" } }, "Connect your store, sync your catalogue and add one script. TryOn handles the 3D models and the try-on.")),
      modelCanvas("/models3d/TO-AVI-01.glb", { width: 640, height: 380, spin: true })),
    h("section", { class: "auth-form" }, form)));
  document.title = reg ? "Create account · TryOn" : "Sign in · TryOn";
}

// ═══ overview ═════════════════════════════════════════════════════════════
async function overview(page) {
  const [o, st] = await Promise.all([api("/dashboard/overview"), api("/dashboard/status"), ]);
  const nextIdx = st.steps.findIndex((s) => !s.done);
  const target = { store: "integration", sync: "products", models: "assets", script: "integration", tryon: "integration" };
  const store = o.store;
  page.replaceChildren(
    head(o.tenant.name, "Your virtual try-on at a glance."),
    h("div", { class: "split" },
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Connected website"), h("p", { class: "hint" }, "Where your customers try on your frames."))),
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
      stat(o.counts.products, "Synchronised products"), stat(o.counts.with_model, "With a 3D model"), stat(o.counts.without_model, "Without a 3D model"), stat(o.counts.sessions, "Try-on sessions")),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Recent activity")),
      o.activity.length ? h("ul", { class: "feed" }, o.activity.map((a) => h("li", {}, h("span", {}, a.text), h("time", {}, ago(a.at))))) : h("p", { class: "mute" }, "Nothing yet. Connect your website and synchronise your products to get started.")));
}
const stat = (v, l) => h("div", { class: "stat" }, h("div", { class: "v" }, String(v)), h("div", { class: "l" }, l));

// ═══ products ═════════════════════════════════════════════════════════════
async function products(page) {
  const storeInfo = (await api("/dashboard/store")).store;
  const body = h("div"), result = h("div");
  let q = "";
  const syncBtn = h("button", { class: "btn primary", type: "button", onclick: () => {
    if (!storeInfo) { toast("Connect your website first."); return go("integration"); }
    busy(syncBtn, async () => {
      result.replaceChildren();
      try { showSummary(result, await api("/dashboard/sync", { method: "POST" })); await load(); }
      catch (ex) { result.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
    });
  } }, "Sync products");
  const search = h("input", { type: "search", placeholder: "Search name or SKU", "aria-label": "Search products", style: { width: "240px" }, oninput: (e) => { q = e.target.value; clearTimeout(search._t); search._t = setTimeout(load, 220); } });
  page.replaceChildren(head("Products", "Synchronised from your website. Name, price and images stay owned by your store; here you decide what is offered in the try-on.", search, syncBtn), result, body);
  async function load() {
    const { items } = await api(`/dashboard/products?q=${encodeURIComponent(q)}`);
    if (!items.length) {
      body.replaceChildren(q ? h("div", { class: "empty" }, h("h3", {}, "No matches"), h("p", {}, "Try another name or SKU.")) : h("div", { class: "empty" },
        h("h3", {}, "No products yet"), h("p", {}, storeInfo ? "Click Sync products to read the catalogue from your website." : "Connect your website, then synchronise its catalogue."),
        storeInfo ? null : h("a", { class: "btn primary", href: "#/integration" }, "Connect your website")));
      return;
    }
    body.replaceChildren(h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Product", "SKU", "Price", "3D try-on", "Offered in widget", "Last synced"].map((t, i) => h("th", { class: i === 2 ? "num" : "" }, t)))),
      h("tbody", {}, items.map((p) => h("tr", {},
        h("td", {}, h("div", { class: "pcell" }, p.image_url ? h("img", { src: p.image_url, alt: "", loading: "lazy" }) : h("span"), h("div", {}, h("div", { class: "n" }, p.name), p.status === "inactive" ? chip("Removed from store", "warn") : null))),
        h("td", {}, h("span", { class: "mono" }, p.sku)),
        h("td", { class: "num" }, money(p.price, p.currency)),
        h("td", {}, p.model ? chip(p.model.source === "demo_library" ? "3D ready · demo model" : "3D ready", "good") : chip("No 3D model", "warn")),
        h("td", {}, (() => { const i = h("input", { type: "checkbox", "aria-label": `Offer ${p.name} in the widget`, onchange: async (e) => { try { await api(`/dashboard/products/${p.id}`, { method: "PATCH", json: { published: e.target.checked } }); } catch (ex) { e.target.checked = !e.target.checked; toast(ex.message); } } }); i.checked = p.published; return h("label", { class: "switch" }, i, h("span")); })()),
        h("td", { class: "mute" }, ago(p.last_synced_at))))))));
  }
  await load();
}
function showSummary(el, s) {
  el.replaceChildren(h("section", { class: "panel" },
    h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Synchronisation finished"), h("p", { class: "hint" }, `${s.received} products read in ${s.duration_ms} ms`))),
    h("div", { class: "row wrap" }, chip(`${s.created} new`, s.created ? "good" : ""), chip(`${s.updated} updated`), chip(`${s.unchanged} unchanged`), s.deactivated ? chip(`${s.deactivated} removed from store`, "warn") : null,
      chip(`${s.models_matched} linked to 3D models`, s.models_matched ? "good" : ""), chip(`${s.without_model} without a 3D model`, s.without_model ? "warn" : "good")),
    s.errors && s.errors.length ? h("div", { class: "msg warn", style: { marginTop: "12px" } }, `${s.errors.length} product(s) skipped: ${s.errors.slice(0, 3).join("; ")}`) : null,
    s.without_model ? h("p", { class: "mute", style: { marginTop: "12px" } }, "Products without a 3D model cannot be tried on yet. Add models under ", h("a", { href: "#/assets" }, "3D assets"), ".") : null));
}

// ═══ 3D assets ════════════════════════════════════════════════════════════
async function assets(page) {
  const [{ items, unassigned_products }, lib, prods] = await Promise.all([api("/dashboard/assets"), api("/dashboard/library"), api("/dashboard/products")]);
  const all = prods.items;
  const productSelect = (selected, onchange, placeholder) => {
    const s = h("select", { "aria-label": placeholder, onchange }, h("option", { value: "" }, placeholder), all.map((p) => h("option", { value: p.id, ...(String(p.id) === String(selected) ? { selected: true } : {}) }, `${p.name} (${p.sku})`)));
    return s;
  };
  const preview = (title, url) => {
    const c = modelCanvas(withToken(url), { width: 960, height: 540, spin: true });
    const m = h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": title, onclick: (e) => { if (e.target === m) close(); } },
      h("div", { class: "modal-card" }, h("div", { class: "row" }, h("h2", { style: { font: "400 26px var(--serif)" } }, title), h("span", { class: "grow" }), h("button", { class: "btn small", type: "button", onclick: () => close() }, "Close")), c));
    const close = () => { c._stop(); m.remove(); document.removeEventListener("keydown", esc); };
    const esc = (e) => { if (e.key === "Escape") close(); };
    document.addEventListener("keydown", esc);
    document.body.append(m);
  };
  const reload = () => assets(page);

  const file = h("input", { type: "file", accept: ".glb,model/gltf-binary", required: true });
  const unit = h("select", {}, h("option", { value: "m" }, "Metres"), h("option", { value: "cm" }, "Centimetres"), h("option", { value: "mm" }, "Millimetres"));
  const target = productSelect("", null, "Don't assign yet");
  const hint = h("input", { type: "text", placeholder: "e.g. SKU-001", maxlength: 60 });
  const upMsg = h("div");
  const upForm = h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault(); upMsg.replaceChildren();
    const fd = new FormData(); fd.append("file", file.files[0]); fd.append("unit", unit.value);
    if (target.value) fd.append("product_id", target.value); if (hint.value.trim()) fd.append("sku_hint", hint.value.trim());
    try { await busy(upForm.querySelector("button[type=submit]"), () => api("/dashboard/assets", { method: "POST", form: fd })); toast("Model uploaded"); reload(); }
    catch (ex) { upMsg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  } },
  h("div", { class: "form-grid" }, field("Model file (.glb)", file), field("Model units", unit, "How the file was exported. TryOn rescales it to real size."),
    field("Assign to product", target, "Or leave it and set a SKU: the next sync links it by SKU."), field("SKU to match", hint)),
  upMsg, h("div", {}, h("button", { class: "btn primary", type: "submit" }, "Upload model")));

  page.replaceChildren(
    head("3D assets", "TryOn stores and serves the 3D models for your products. Each model belongs to your tenant only."),
    h("div", { class: "stats" }, stat(items.filter((a) => a.product_id).length, "Products with a model"), stat(unassigned_products.length, "Products without a model"), stat(items.filter((a) => !a.product_id).length, "Uploaded, not assigned")),
    h("section", { class: "stack" }, h("h2", { style: { font: "400 28px var(--serif)" } }, "Your models"),
      items.length ? h("div", { class: "cards" }, items.map((a) => h("article", { class: "mcard" },
        h("div", { class: "pv" }, modelCanvas(withToken(`/api/v1/dashboard/assets/${a.id}/file`)), h("button", { class: "btn small zoom", type: "button", onclick: () => preview(a.name || "Model", `/api/v1/dashboard/assets/${a.id}/file`) }, "Preview")),
        h("div", { class: "meta" }, h("div", { class: "n" }, a.name || `Model ${a.id}`),
          h("div", { class: "row wrap" }, chip(a.status === "ready" ? "Ready" : a.status, a.status === "ready" ? "good" : "warn"), chip(a.source === "demo_library" ? "Demo model" : "Uploaded"), h("span", { class: "mute", style: { fontSize: "12.5px" } }, bytes(a.size_bytes))),
          a.product_id ? h("div", { class: "mute", style: { fontSize: "13.5px" } }, "Used for ", h("strong", {}, a.product_name), " ", h("span", { class: "mono" }, a.product_sku)) : h("div", { class: "msg warn", style: { padding: "6px 10px", fontSize: "13px" } }, "Not assigned to a product"),
          productSelect(a.product_id, async (e) => { if (!e.target.value) return; try { await api(`/dashboard/assets/${a.id}/assign`, { method: "POST", json: { product_id: +e.target.value } }); toast("Model assigned"); reload(); } catch (ex) { toast(ex.message); } }, a.product_id ? "Move to another product…" : "Assign to a product…"),
          h("button", { class: "link-btn", type: "button", onclick: async () => { if (!confirm("Remove this model? The product will show as unavailable for 3D try-on.")) return; try { await api(`/dashboard/assets/${a.id}`, { method: "DELETE" }); reload(); } catch (ex) { toast(ex.message); } } }, "Remove model")))))
        : h("div", { class: "empty" }, h("h3", {}, "No models yet"), h("p", {}, "Synchronise your products to link the demo models by SKU, upload your own .glb below, or pick one from the demo library."))),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Upload a model"), h("p", { class: "hint" }, "Binary glTF (.glb), up to 25 MB, front of the frames facing forward."))), upForm),
    h("section", { class: "stack" }, h("div", {}, h("h2", { style: { font: "400 28px var(--serif)" } }, "Demo model library"), h("p", { class: "mute" }, "Sample sunglasses that ship with TryOn. Assigning one copies it into your own storage.")),
      h("div", { class: "cards" }, lib.items.map((m) => {
        const match = all.find((p) => p.sku.toUpperCase() === m.sku.toUpperCase());
        const sel = productSelect(match ? match.id : "", null, "Choose a product…");
        return h("article", { class: "mcard" },
          h("div", { class: "pv" }, m.thumb_url ? h("img", { src: m.thumb_url, alt: m.name, loading: "lazy" }) : null, h("button", { class: "btn small zoom", type: "button", onclick: () => preview(m.name, `/api/v1/dashboard/library/${m.sku}/file`) }, "Preview")),
          h("div", { class: "meta" }, h("div", { class: "n" }, m.name), h("div", { class: "mute mono" }, m.sku), sel,
            h("button", { class: "btn small", type: "button", onclick: async () => { if (!sel.value) return toast("Choose a product first."); try { await api("/dashboard/library/assign", { method: "POST", json: { library_sku: m.sku, product_id: +sel.value } }); toast("Model assigned"); reload(); } catch (ex) { toast(ex.message); } } }, "Use for this product")));
      }))));
}

// ═══ widget customisation ═════════════════════════════════════════════════
async function widget(page) {
  const { settings: cur } = await api("/dashboard/widget");
  const st = { ...cur };
  const lum = (hex) => { const n = parseInt(hex.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }).reduce((a, v, i) => a + v * [0.2126, 0.7152, 0.0722][i], 0); };
  const prev = h("div", { class: "wprev" });
  const paint = () => {
    prev.className = `wprev ${st.theme === "dark" ? "dark" : ""}`;
    prev.style.setProperty("--brand", st.primary_color); prev.style.setProperty("--on-brand", lum(st.primary_color) > 0.45 ? "#111" : "#fff");
    prev.style.setProperty("--r", { sharp: "4px", soft: "12px", round: "22px" }[st.radius]);
    if (st.theme !== "dark") prev.style.background = st.secondary_color; else prev.style.background = "";
    prev.replaceChildren(
      h("div", { class: "wbar" }, st.logo_url ? h("img", { src: st.logo_url, alt: "" }) : h("span", {}, session.me.tenant.name), h("span", { "aria-hidden": "true" }, "✕")),
      h("div", { class: "wbody" }, h("div", { class: "wstage" }, "See them on your face"), h("button", { class: "wbtn", type: "button", tabindex: -1 }, "Upload a photo"),
        h("div", { class: "mute", style: { fontSize: "13px", marginTop: "4px" } }, "Your product page button:"), h("button", { class: "wbtn page-btn", type: "button", tabindex: -1 }, st.button_text || "Try on")));
  };
  const color = (key, label) => {
    const t = h("input", { type: "text", value: st[key], maxlength: 7, "aria-label": `${label} (hex)`, oninput: (e) => { if (/^#[0-9a-fA-F]{6}$/.test(e.target.value)) { st[key] = e.target.value; c.value = st[key]; paint(); } } });
    const c = h("input", { type: "color", value: st[key], "aria-label": label, style: { width: "46px", height: "42px", padding: "2px", border: "1px solid var(--line-2)", borderRadius: "10px", background: "#fff" }, oninput: (e) => { st[key] = e.target.value; t.value = st[key]; paint(); } });
    return field(label, h("div", { class: "row" }, c, t));
  };
  const logoUrl = h("input", { type: "text", value: st.logo_url, placeholder: "https://… or upload below", oninput: (e) => { st.logo_url = e.target.value.trim(); paint(); } });
  const logoFile = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/svg+xml", onchange: async () => {
    if (!logoFile.files[0]) return; const fd = new FormData(); fd.append("file", logoFile.files[0]);
    try { const r = await api("/dashboard/widget/logo", { method: "POST", form: fd }); st.logo_url = r.settings.logo_url; logoUrl.value = st.logo_url; paint(); toast("Logo uploaded"); } catch (ex) { toast(ex.message); }
  } });
  const btnText = h("input", { type: "text", value: st.button_text, maxlength: 40, oninput: (e) => { st.button_text = e.target.value; paint(); } });
  const sel = (key, opts) => h("select", { onchange: (e) => { st[key] = e.target.value; paint(); } }, opts.map(([v, l]) => h("option", { value: v, ...(st[key] === v ? { selected: true } : {}) }, l)));
  const msg = h("div");
  const save = h("button", { class: "btn primary", type: "button", onclick: () => busy(save, async () => {
    try { await api("/dashboard/widget", { method: "PUT", json: st }); msg.replaceChildren(h("div", { class: "msg good" }, "Saved. New try-on sessions use these settings straight away.")); }
    catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  }) }, "Save widget settings");
  paint();
  page.replaceChildren(head("Widget", "Brand the try-on window your customers see. Settings belong to your tenant only."),
    h("div", { class: "split" },
      h("section", { class: "panel stack" }, h("div", { class: "form-grid" }, color("primary_color", "Primary colour"), color("secondary_color", "Background colour"),
        field("Button text", btnText, "Shown on your product page button"), field("Appearance", sel("theme", [["light", "Light"], ["dark", "Dark"]])),
        field("Corners", sel("radius", [["sharp", "Sharp"], ["soft", "Soft"], ["round", "Round"]])), field("Language", sel("language", [["en", "English"]])),
        h("div", { class: "full" }, field("Logo", h("div", { class: "stack" }, logoUrl, logoFile), "PNG, JPG, WebP or SVG, up to 512 KB. Leave empty to show your store name."))), msg, h("div", {}, save)),
      h("div", { class: "stack" }, h("div", { class: "mute", style: { fontSize: "13.5px" } }, "Live preview"), prev)));
}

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
  page.replaceChildren(head("Website integration", "Connect your store, then add one script to your website. You do the same steps any retailer would."),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "1. Connect your website"), h("p", { class: "hint" }, "TryOn reads your catalogue from your own website. Your store stays the source of truth for names, prices and images."))), connect),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "2. Allowed domains"), h("p", { class: "hint" }, "The try-on only opens on these websites."))), domains),
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "3. Install the script"), h("p", { class: "hint" }, "Paste this once into your website's pages, just before the closing </body> tag.")),
      scriptStep.done ? chip(`Script detected · ${ago(status.sdk_last_seen_at)}`, "good") : chip("Script not detected yet", "warn")),
      copyBox(info.script_snippet, { multiline: true }),
      h("div", { class: "mute" }, "Then put this button on each product page. TryOn matches it to your product by SKU:"), copyBox(info.button_snippet, { multiline: true }),
      h("div", { class: "row wrap" }, h("button", { class: "btn small", type: "button", onclick: () => integration(page) }, "Check again"), h("span", { class: "mute", style: { fontSize: "13.5px" } }, "The script reports back the first time a page with it loads."))),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "4. Synchronise products"), h("p", { class: "hint" }, "Once connected, bring your catalogue into TryOn."))), h("a", { class: "btn primary", href: "#/products" }, "Go to products")),
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "API keys"), h("p", { class: "hint" }, "The public key goes in your script and can only open try-on sessions. The secret key is for your own server (for example to push products) and must never appear in a web page."))),
      h("div", {}, h("div", { class: "mute", style: { fontSize: "13px", marginBottom: "4px" } }, "Public key"), copyBox(info.public_key)),
      h("div", {}, h("div", { class: "mute", style: { fontSize: "13px", marginBottom: "4px" } }, "Secret key"), h("div", { class: "row wrap" }, h("code", { class: "mono" }, `${info.secret_prefix}…  (shown once when created)`),
        h("button", { class: "btn small", type: "button", onclick: async () => { if (!confirm("Create a new secret key? The old one stops working immediately.")) return; try { const r = await api("/dashboard/integration/rotate-secret", { method: "POST" }); secretOut.replaceChildren(h("div", { class: "msg warn" }, "Copy it now. You will not see it again."), copyBox(r.secret_key)); } catch (ex) { toast(ex.message); } } }, "Create new secret key")), secretOut)));
}

// ═══ analytics ════════════════════════════════════════════════════════════
async function analytics(page) {
  const a = await api("/dashboard/analytics");
  const max = Math.max(1, ...a.series.map((p) => p.sessions));
  const label = { widget_opened: "Opened the try-on", photo_analyzed: "Tried on with a photo", live_started: "Started the live camera", product_switched: "Switched frames", snapshot_saved: "Saved a picture", analysis_failed: "Photo could not be used" };
  page.replaceChildren(head("Analytics", "Counted from real try-on activity on your website."),
    h("div", { class: "stats" }, stat(a.sessions, "Try-on sessions"), stat(a.photos_analyzed, "Photos tried on"), stat(a.live_sessions, "Live camera sessions"), stat(a.snapshots, "Pictures saved")),
    h("div", { class: "split" },
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Sessions, last 14 days")),
        h("div", { class: "bars", role: "img", "aria-label": "Sessions per day" }, a.series.map((p) => h("div", { style: { height: `${(p.sessions / max) * 100}%` }, title: `${p.date}: ${p.sessions}` }))),
        h("div", { class: "bars-x" }, h("span", {}, a.series[0].date.slice(5)), h("span", {}, a.series[a.series.length - 1].date.slice(5)))),
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Most tried products")),
        a.top_products.length ? h("ul", { class: "feed" }, a.top_products.map((p) => h("li", {}, h("span", {}, p.name, " ", h("span", { class: "mono mute" }, p.sku)), h("strong", {}, String(p.opens))))) : h("p", { class: "mute" }, "No try-ons yet."))),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Recent events")),
      a.recent.length ? h("ul", { class: "feed" }, a.recent.map((e) => h("li", {}, h("span", {}, label[e.type] || e.type, e.name ? ` · ${e.name}` : "", e.origin ? h("span", { class: "mute" }, ` · ${e.origin}`) : null), h("time", {}, ago(e.at))))) : h("p", { class: "mute" }, "Nothing yet. Open a product on your website and click the try-on button.")));
}

// ═══ settings ═════════════════════════════════════════════════════════════
async function settings(page) {
  const s = await api("/dashboard/settings");
  const name = h("input", { type: "text", value: s.tenant.name, minlength: 2 });
  const msg = h("div");
  const row = (k, v) => h("div", { class: "row", style: { padding: "9px 0", borderTop: "1px solid var(--line)" } }, h("span", { class: "mute", style: { width: "150px" } }, k), v);
  page.replaceChildren(head("Settings"),
    h("section", { class: "panel stack" }, h("h2", {}, "Your retailer account"),
      field("Store name", name), msg, h("div", {}, h("button", { class: "btn primary", type: "button", onclick: async (e) => { try { await busy(e.currentTarget, () => api("/dashboard/settings", { method: "PUT", json: { name: name.value } })); session.me.tenant.name = name.value; msg.replaceChildren(h("div", { class: "msg good" }, "Saved.")); } catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); } } }, "Save"))),
    h("section", { class: "panel" }, h("h2", { style: { marginBottom: "10px" } }, "Details"),
      row("Tenant ID", h("span", { class: "mono" }, s.tenant.public_id)), row("Slug", h("span", { class: "mono" }, s.tenant.slug)), row("Status", chip(s.tenant.status, s.tenant.status === "active" ? "good" : "bad")),
      row("Created", h("span", {}, new Date(s.tenant.created_at).toLocaleDateString())), row("Signed in as", h("span", {}, `${s.user.email} (${s.user.role})`)), row("Model storage", h("span", { class: "mono" }, s.storage_dir))));
}

// ═══ platform admin ═══════════════════════════════════════════════════════
async function admin(page) {
  const a = await api("/admin/overview");
  page.replaceChildren(head("Platform admin", "All retailers on this TryOn installation."),
    h("div", { class: "stats" }, stat(a.totals.tenants, "Tenants"), stat(a.totals.users, "Users"), stat(a.totals.products, "Products"), stat(a.totals.models, "3D models"), stat(a.totals.sessions, "Try-on sessions")),
    h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Tenant", "Website", "Products", "3D models", "Sessions", "Last sync", "Status"].map((t) => h("th", {}, t)))),
      h("tbody", {}, a.tenants.map((t) => h("tr", {}, h("td", {}, h("div", { class: "n", style: { fontWeight: 600 } }, t.name), h("div", { class: "mono mute" }, t.public_id)), h("td", {}, t.store_url || h("span", { class: "mute" }, "not connected")),
        h("td", { class: "num" }, t.products), h("td", { class: "num" }, t.models), h("td", { class: "num" }, t.sessions), h("td", { class: "mute" }, ago(t.last_synced_at)),
        h("td", {}, h("div", { class: "row" }, chip(t.status, t.status === "active" ? "good" : "bad"), h("button", { class: "link-btn", type: "button", onclick: async () => { try { await api(`/admin/tenants/${t.id}`, { method: "PATCH", json: { status: t.status === "active" ? "suspended" : "active" } }); admin(page); } catch (ex) { toast(ex.message); } } }, t.status === "active" ? "Suspend" : "Activate")))))))));
}

route();
