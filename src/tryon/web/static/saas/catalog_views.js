// Dashboard views for the multi-category catalogue: products (create / edit / delete / filter), 3D models (upload, check,
// preview, assign), the placement editor with a live preview, widget settings, SDK 2 integration and analytics.
// Every number shown comes from the API; nothing here is mocked.
import { api, h, toast, money, ago, bytes, copyBox, chip, busy, withToken, session } from "./core.js";
import { modelCanvas, loadGlb } from "./preview.js";
import { imageSection } from "./image_views.js";
import { confirmDialog } from "./widgets.js";
import { render } from "../js/soft3d/engine.js";
import { createAdapter } from "../engine/engine.js";
import { compose } from "../engine/compose.js";
import { cameraFor } from "../engine/face.js";
import { referenceHead, facePose, referenceBody, drawMannequin } from "../engine/preview.js";

const go = (route) => { location.hash = `#/${route}`; };
const field = (label, input, help) => h("div", { class: "field" }, h("label", {}, label), input, help ? h("p", { class: "help" }, help) : null);
const head = (title, sub, ...actions) => h("div", { class: "page-head" }, h("div", {}, h("h1", {}, title), sub ? h("p", { class: "mute" }, sub) : null), h("div", { class: "row wrap" }, ...actions));
const stat = (v, l) => h("div", { class: "stat" }, h("div", { class: "v" }, String(v)), h("div", { class: "l" }, l));
const select = (options, value, props = {}) => h("select", props, options.map(([v, l]) => h("option", { value: v, ...(String(v) === String(value) ? { selected: true } : {}) }, l)));
const params = () => new URLSearchParams((location.hash.split("?")[1] || ""));
let CATS = null;
async function categories() { if (!CATS) CATS = (await api("/dashboard/categories")).items; return CATS; }
const catLabel = (key) => (CATS && CATS.find((c) => c.key === key) || { label: key }).label;
const REASONS = { no_model: "Needs a 3D model or image", inactive: "Inactive", unpublished: "Try-on off", tracker_unavailable: "Tracker not installed", not_found: "Not found" };
const tryonChip = (t, kind) => (t.available ? chip(kind === "image" ? "Image try-on ready" : kind === "model" ? "3D try-on ready" : "Try-on ready", "good") : chip(REASONS[t.reason] || t.reason || "Unavailable", t.reason === "unpublished" ? "" : "warn"));

// ═══ products ═════════════════════════════════════════════════════════════
export async function productsView(page) {
  const cats = await categories();
  const storeInfo = (await api("/dashboard/store")).store;
  const body = h("div"), result = h("div");
  const state = { q: "", category: params().get("category") || "", status: "", ready: params().get("ready") || "" };
  const search = h("input", { type: "search", placeholder: "Search name or product ID", "aria-label": "Search products", style: { width: "220px" },
    oninput: (e) => { state.q = e.target.value; clearTimeout(search._t); search._t = setTimeout(load, 220); } });
  const fCat = select([["", "All categories"], ...cats.map((c) => [c.key, c.label])], state.category, { "aria-label": "Category", onchange: (e) => { state.category = e.target.value; load(); } });
  const fStatus = select([["", "Any status"], ["active", "Active"], ["inactive", "Inactive"]], "", { "aria-label": "Status", onchange: (e) => { state.status = e.target.value; load(); } });
  const fReady = select([["", "Any try-on state"], ["yes", "Try-on ready"], ["model", "3D try-on"], ["image", "Image try-on"], ["no", "Needs a model or image"]], state.ready, { "aria-label": "Try-on readiness", onchange: (e) => { state.ready = e.target.value; load(); } });
  const syncBtn = storeInfo ? h("button", { class: "btn", type: "button", onclick: () => busy(syncBtn, async () => {
    result.replaceChildren();
    try { const s = await api("/dashboard/sync", { method: "POST" }); result.replaceChildren(h("div", { class: "msg good" }, `Synchronised: ${s.created} new, ${s.updated} updated, ${s.models_matched} linked to 3D models${s.models_imported ? `, ${s.models_imported} 3D models imported from your website` : ""}${s.images_imported ? `, ${s.images_imported} try-on pictures imported` : ""}.`),
      ...(s.errors && s.errors.length ? [h("div", { class: "msg warn" }, s.errors.slice(0, 5).join(" · ") + (s.errors.length > 5 ? ` (+${s.errors.length - 5} more)` : ""))] : [])); await load(); }
    catch (ex) { result.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  }) }, "Sync from store") : null;
  page.replaceChildren(
    head("Products", "Create products here, or synchronise them from your store. The product ID is what your website passes to the SDK.",
      h("a", { class: "btn primary", href: "#/product?new=1" }, "New product"), syncBtn),
    h("div", { class: "row wrap", style: { marginBottom: "14px" } }, search, fCat, fStatus, fReady), result, body);

  async function load() {
    const qs = new URLSearchParams({ q: state.q, category: state.category, status: state.status, ready: state.ready });
    const { items } = await api(`/dashboard/products?${qs}`);
    if (!items.length) {
      body.replaceChildren(h("div", { class: "empty" }, h("h3", {}, state.q || state.category || state.status || state.ready ? "No matches" : "No products yet"),
        h("p", {}, "Create a product, give it a 3D model or a try-on picture, and it can be tried on from your website."), h("a", { class: "btn primary", href: "#/product?new=1" }, "New product")));
      return;
    }
    body.replaceChildren(h("div", { class: "table-wrap" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Product", "Product ID", "Category", "Price", "Try-on", "Offered", ""].map((t, i) => h("th", { class: i === 3 ? "num" : "" }, t)))),
      h("tbody", {}, items.map((p) => h("tr", {},
        h("td", {}, h("div", { class: "pcell" }, p.image_url ? h("img", { src: p.image_url, alt: "", loading: "lazy" }) : h("span"),
          h("div", {}, h("div", { class: "n" }, p.name), h("div", { class: "row wrap", style: { gap: "6px" } }, p.status === "inactive" ? chip("Inactive", "warn") : null,
            chip(p.source === "sync" ? "From store feed" : p.source === "api" ? "Via API" : "Manual"))))),
        h("td", {}, h("span", { class: "mono" }, p.sku)),
        h("td", {}, catLabel(p.category)),
        h("td", { class: "num" }, money(p.price, p.currency)),
        h("td", {}, tryonChip(p.tryon, p.tryon_kind), p.tryon.available ? null : h("div", { class: "mute", style: { fontSize: "12px", marginTop: "3px" } }, p.tryon.message)),
        h("td", {}, (() => { const i = h("input", { type: "checkbox", "aria-label": `Offer ${p.name} in the try-on`, onchange: async (e) => { try { await api(`/dashboard/products/${p.id}`, { method: "PATCH", json: { published: e.target.checked } }); load(); } catch (ex) { e.target.checked = !e.target.checked; toast(ex.message); } } }); i.checked = p.published; return h("label", { class: "switch" }, i, h("span")); })()),
        h("td", {}, h("a", { class: "btn small", href: `#/product?id=${p.id}` }, "Edit"))))))));
  }
  await load();
}

// ═══ one product ══════════════════════════════════════════════════════════
export async function productView(page) {
  const cats = await categories();
  const id = params().get("id");
  const p = id ? await api(`/dashboard/products/${id}`) : null;
  const synced = p && p.source === "sync";
  const v = p || { sku: "", name: "", category: params().get("category") || "headwear", price: null, currency: "USD", description: "", image_url: "", product_url: "", images: [], status: "active", published: true };
  const inp = (key, props = {}) => h("input", { type: "text", value: v[key] ?? "", disabled: synced && ["sku", "name", "price", "currency", "image_url", "product_url", "description"].includes(key), ...props });
  const f = {
    sku: inp("sku", { required: true, maxlength: 80, pattern: "[A-Za-z0-9._\\-]+", placeholder: "CAP-001" }), name: inp("name", { required: true, maxlength: 255 }),
    category: select(cats.map((c) => [c.key, c.label]), v.category), price: inp("price", { type: "number", step: "0.01", min: "0", value: v.price ?? "" }),
    currency: inp("currency", { maxlength: 8 }), image_url: inp("image_url", { placeholder: "https://…" }), product_url: inp("product_url", { placeholder: "https://your-store/products/…" }),
    description: h("textarea", { rows: 3, disabled: synced }, v.description || ""),
    images: h("textarea", { rows: 3, placeholder: "One picture address per line" }, (v.images || []).map((i) => i.url).join("\n")),
    status: select([["active", "Active"], ["inactive", "Inactive"]], v.status, { disabled: synced }),
  };
  const pub = h("input", { type: "checkbox" }); pub.checked = v.published !== false;
  const msg = h("div");
  const form = h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault(); msg.replaceChildren();
    const images = f.images.value.split("\n").map((s) => s.trim()).filter(Boolean);
    const json = synced ? { category_key: f.category.value, published: pub.checked, images }
      : { sku: f.sku.value.trim(), name: f.name.value.trim(), description: f.description.value, price: f.price.value === "" ? null : +f.price.value, currency: f.currency.value || "USD",
          image_url: f.image_url.value.trim(), product_url: f.product_url.value.trim(), status: f.status.value, published: pub.checked, images };
    try {
      if (p) {
        if (json.category_key === undefined) json.category_key = f.category.value;
        if (p.category !== f.category.value && !(await confirmDialog("Please confirm", "Changing the category removes this product's placement configuration. Continue?", { ok: "Continue" }))) return;
        await busy(form.querySelector("button[type=submit]"), () => api(`/dashboard/products/${p.id}`, { method: "PATCH", json }));
        toast("Saved"); productView(page);
      } else {
        const r = await busy(form.querySelector("button[type=submit]"), () => api("/dashboard/products", { method: "POST", json: { ...json, category: f.category.value } }));
        toast("Product created. Now add its 3D model or a try-on picture."); go(`product?id=${r.id}`);
      }
    } catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  } },
  synced ? h("div", { class: "msg" }, "This product comes from your store's feed: name, price and pictures are managed there. You can change its category, gallery and whether it is offered.") : null,
  h("div", { class: "form-grid" }, field("Product ID (SKU)", f.sku, "Your website opens the try-on with this ID."), field("Name", f.name),
    field("Category", f.category, "Decides how the product is tracked and drawn."), field("Status", f.status),
    field("Price", f.price), field("Currency", f.currency), field("Main picture", f.image_url), field("Product page", f.product_url),
    h("div", { class: "full" }, field("Description", f.description)), h("div", { class: "full" }, field("Gallery pictures", f.images)),
    field("Offer in the try-on", h("label", { class: "switch" }, pub, h("span")))),
  msg, h("div", { class: "row wrap" }, h("button", { class: "btn primary", type: "submit" }, p ? "Save product" : "Create product"), h("a", { class: "btn", href: "#/products" }, "Back to products")));

  const sections = [head(p ? p.name : "New product", p ? `Product ID ${p.sku} · ${catLabel(p.category)}` : "Create a product, then add its 3D model or a try-on picture.",
    p ? tryonChip(p.tryon, p.tryon_kind) : null), h("section", { class: "panel" }, form)];
  if (p) {
    sections.push(await modelSection(p, () => productView(page)));
    if (p.models.length) sections.push(await placementSection(p));
    sections.push(await imageSection(p, () => productView(page)));
    sections.push(h("section", { class: "panel row wrap" }, h("div", { class: "grow" }, h("h2", {}, "Test it"), h("p", { class: "hint" }, "Open the real widget for this product, exactly as your shoppers will see it.")),
      h("button", { class: "btn primary", type: "button", disabled: !p.tryon.available, onclick: () => openTest(p) }, "Test in widget"),
      h("button", { class: "btn danger", type: "button", onclick: async () => {
        if (!(await confirmDialog("Please confirm", `Delete ${p.name} and its 3D models? This cannot be undone.`, { ok: "Continue" }))) return;
        try { const r = await api(`/dashboard/products/${p.id}`, { method: "DELETE" }); if (r.warning) toast(r.warning, 7000); go("products"); } catch (ex) { toast(ex.message); }
      } }, "Delete product")));
  }
  page.replaceChildren(...sections);
}

// ── the product's 3D models ──
function reportBox(validation) {
  if (!validation) return null;
  const r = validation.report || validation;
  const size = r.bounds && r.bounds.size ? r.bounds.size.map((x) => `${(x * (validation.suggested_config ? ({ m: 100, cm: 1, mm: 0.1, in: 2.54 }[validation.suggested_config.units] || 100) : 100)).toFixed(1)}`).join(" × ") + " cm" : "";
  return h("div", { class: "report" },
    h("div", { class: "row wrap" }, chip(r.ok ? "Model checked" : "Problems found", r.ok ? "good" : "bad"), chip(`${(r.triangles || 0).toLocaleString()} triangles`), chip(`${r.meshes || 0} meshes`),
      r.textures ? chip(`${r.textures} textures`) : null, validation.format ? chip(validation.format.toUpperCase()) : null, size ? chip(size) : null,
      validation.suggested_config ? chip(`units: ${validation.suggested_config.units}`) : null),
    ...(r.errors || []).map((e) => h("div", { class: "msg bad" }, e)),
    ...(r.warnings || []).map((w) => h("div", { class: "msg warn" }, w)),
    ...((validation.notes || []).map((n) => h("p", { class: "mute", style: { fontSize: "13px" } }, n))));
}

async function modelSection(p, reload) {
  const cat = CATS.find((c) => c.key === p.category);
  const files = h("input", { type: "file", multiple: true, accept: ".glb,.gltf,.bin,.png,.jpg,.jpeg,.webp,.zip" });
  const slot = select(cat.slots.map((s) => [s, { main: "Main model", pair: "Both ears (one model)", left: "Wearer's left ear", right: "Wearer's right ear" }[s] || s]), cat.slots[0]);
  const unit = select([["", "Detect automatically"], ["m", "Metres"], ["cm", "Centimetres"], ["mm", "Millimetres"], ["in", "Inches"]], "");
  const out = h("div");
  const up = h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault(); out.replaceChildren();
    if (!files.files.length) return toast("Choose the model file(s).");
    const fd = new FormData();
    for (const file of files.files) fd.append("files", file, file.name);
    fd.append("product_id", p.id); fd.append("slot", slot.value); fd.append("category", p.category); if (unit.value) fd.append("unit", unit.value);
    try {
      const a = await busy(up.querySelector("button[type=submit]"), () => api("/dashboard/assets", { method: "POST", form: fd }));
      toast("Model uploaded and checked"); out.replaceChildren(reportBox(a.validation)); setTimeout(reload, 900);
    } catch (ex) { out.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  } }, h("div", { class: "form-grid" }, field("Model files", files, ".glb, or .gltf + .bin + textures, or one .zip"), cat.slots.length > 1 ? field("Slot", slot) : null, field("Units", unit)),
  out, h("div", {}, h("button", { class: "btn primary", type: "submit" }, "Upload and check")));
  const lib = (await api(`/dashboard/library?category=${p.category}`)).items;
  const current = p.models.length ? h("div", { class: "cards" }, p.models.map((m) => h("article", { class: "mcard" },
    h("div", { class: "pv" }, modelCanvas(withToken(`/api/v1/dashboard/assets/${m.asset_id}/file`))),
    h("div", { class: "meta" }, h("div", { class: "n" }, m.name || `Model ${m.asset_id}`),
      h("div", { class: "row wrap" }, chip(m.slot), chip(m.source === "demo_library" ? "Demo model" : (m.format || "glb").toUpperCase()), h("span", { class: "mute", style: { fontSize: "12.5px" } }, bytes(m.size_bytes))),
      reportBox((p.assets || []).find((a) => a.id === m.asset_id)?.validation),
      h("button", { class: "link-btn", type: "button", onclick: async () => { if (!(await confirmDialog("Please confirm", "Remove this model?", { ok: "Continue" }))) return; try { await api(`/dashboard/assets/${m.asset_id}`, { method: "DELETE" }); reload(); } catch (ex) { toast(ex.message); } } }, "Remove model")))))
    : h("p", { class: "mute" }, "No model yet.");
  return h("section", { class: "panel stack" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "3D model"),
    h("p", { class: "hint" }, `${cat.label}: models are checked on upload (format, extensions, geometry, textures, size). Their origin and units don't have to match anything - placement is configured below.`))),
  current, up,
  lib.length ? h("details", {}, h("summary", {}, `Or use a demo model (${lib.length})`), h("div", { class: "row wrap", style: { marginTop: "10px" } }, lib.map((m) =>
    h("button", { class: "btn small", type: "button", onclick: async () => { try { await api("/dashboard/library/assign", { method: "POST", json: { library_sku: m.sku, product_id: p.id } }); toast("Demo model assigned"); reload(); } catch (ex) { toast(ex.message); } } }, m.name)))) : null);
}

// ── placement editor with a live preview ──
async function placementSection(p) {
  const t = await api(`/dashboard/products/${p.id}/tracking`);
  const cat = t.category;
  let cfg = structuredClone(t.config);
  const W = 460, H = cat === "clothing" ? 600 : 520;
  const canvas = h("canvas", { width: W, height: H, class: "place-canvas", role: "img", "aria-label": "Placement preview" });
  const ctx = canvas.getContext("2d");
  const view = { yaw: cat === "earrings" ? 28 : 18, pitch: 0 };
  const adapter = createAdapter(cat, { loadModel: (url) => loadGlb(withToken(url)) });
  const headModel = cat === "clothing" ? null : referenceHead();
  const msg = h("div");
  let ready = false;
  try { await adapter.load(t.models, cfg); ready = true; } catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }

  const draw = () => {
    ctx.fillStyle = "#f3f1ec"; ctx.fillRect(0, 0, W, H);
    if (cat === "clothing") {
      const body = referenceBody(W, H, view.yaw);
      drawMannequin(ctx, body, W, H);
      if (ready) compose(ctx, adapter.render({ body }, W, H, { ss: 1 }), { shadow: true });
    } else {
      const pose = facePose(view.yaw, view.pitch, 52);
      const m = pose.matrix;
      const img = render(headModel, { pose: { R: [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]], t: [m[3], m[7], m[11]], scale: 1 }, camera: cameraFor(W, H), unit: 1, ss: 1 });
      if (img) compose(ctx, { layers: [img] }, { shadow: false });
      if (ready) compose(ctx, adapter.render({ pose }, W, H, { ss: 2, mirrored: false }));
    }
  };
  let pending = 0;
  const update = () => { cancelAnimationFrame(pending); pending = requestAnimationFrame(() => { try { adapter.setConfig(cfg); draw(); } catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); } }); };

  const num = (label, get, set, { min, max, step, unit: u = "" }) => {
    const r = h("input", { type: "range", min, max, step, value: get() });
    const n = h("input", { type: "number", min, max, step, value: get(), style: { width: "84px" } });
    const sync = (val) => { set(+val); r.value = val; n.value = val; update(); };
    r.addEventListener("input", (e) => sync(e.target.value)); n.addEventListener("change", (e) => sync(e.target.value));
    return h("div", { class: "field" }, h("label", {}, `${label}${u ? ` (${u})` : ""}`), h("div", { class: "row" }, r, n));
  };
  const mm = (arr, i) => [() => Math.round(cfg[arr][i] * 1000 * 10) / 10, (val) => { cfg[arr][i] = val / 1000; }];
  const controls = [
    num("Scale", () => cfg.scale, (x) => { cfg.scale = x; }, { min: 0.2, max: 3, step: 0.01 }),
    ...["X (left/right)", "Y (up/down)", "Z (front/back)"].map((l, i) => num(`Move ${l}`, ...mm("offset", i), { min: -150, max: 150, step: 0.5, unit: "mm" })),
    ...["X (tilt)", "Y (turn)", "Z (roll)"].map((l, i) => num(`Rotate ${l}`, () => cfg.rotation[i], (x) => { cfg.rotation[i] = x; }, { min: -180, max: 180, step: 1, unit: "°" })),
  ];
  const unitsSel = select([["m", "Metres"], ["cm", "Centimetres"], ["mm", "Millimetres"], ["in", "Inches"]], cfg.units, { onchange: (e) => { cfg.units = e.target.value; update(); } });
  controls.push(field("Model units", unitsSel, "Change only if the model is drawn 100× too big or small."));
  const pivotIn = h("input", { type: "text", value: cfg.pivot.join(", "), onchange: (e) => { const v = e.target.value.split(",").map(Number); if (v.length === 3 && v.every(Number.isFinite)) { cfg.pivot = v; update(); } else toast("Pivot: three numbers in metres, e.g. 0, 0.02, 0"); } });
  controls.push(field("Pivot (model metres)", pivotIn, "The point of the model that is put on the anchor."));
  const occ = h("input", { type: "checkbox" }); occ.checked = cfg.occlusion.head !== false; occ.addEventListener("change", () => { cfg.occlusion.head = occ.checked; update(); });
  if (cat !== "clothing") controls.push(field("Hide parts behind the head", h("label", { class: "switch" }, occ, h("span"))));
  const o = cfg.options;
  if (cat === "sunglasses" || cat === "headwear") controls.push(num("Forward tilt", () => o.tilt_deg, (x) => { o.tilt_deg = x; }, { min: -30, max: 30, step: 0.5, unit: "°" }));
  if (cat === "earrings") {
    controls.push(field("Ears", select([["both", "Both ears"], ["left", "Left ear only"], ["right", "Right ear only"]], o.ears, { onchange: (e) => { o.ears = e.target.value; update(); } })));
    controls.push(field("Hanging", select([["gravity", "Hangs straight down"], ["rigid", "Follows the head"]], o.hang, { onchange: (e) => { o.hang = e.target.value; update(); } })));
    controls.push(num("Turned outwards", () => o.face_angle_deg, (x) => { o.face_angle_deg = x; }, { min: -90, max: 90, step: 1, unit: "°" }));
    ["X", "Y", "Z"].forEach((a, i) => controls.push(num(`Earlobe offset ${a}`, () => o.lobe_offset_cm[i], (x) => { o.lobe_offset_cm[i] = x; }, { min: -3, max: 3, step: 0.05, unit: "cm" })));
  }
  if (cat === "clothing") {
    controls.push(field("Body region", select([["upper", "Upper body (tops)"], ["full", "Full length (dresses)"], ["lower", "Lower body (skirts, trousers)"]], o.region, { onchange: (e) => { o.region = e.target.value; update(); } })));
    controls.push(num("Model's joint width", () => o.reference.width_m * 100, (x) => { o.reference.width_m = x / 100; }, { min: 10, max: 80, step: 0.5, unit: "cm" }));
    controls.push(num("Model's joint length", () => o.reference.length_m * 100, (x) => { o.reference.length_m = x / 100; }, { min: 10, max: 120, step: 0.5, unit: "cm" }));
    controls.push(num("Fit width", () => o.fit.width, (x) => { o.fit.width = x; }, { min: 0.5, max: 2, step: 0.01 }));
    controls.push(num("Fit length", () => o.fit.length, (x) => { o.fit.length = x; }, { min: 0.5, max: 2, step: 0.01 }));
    const arms = h("input", { type: "checkbox" }); arms.checked = o.occlusion.arms !== false; arms.addEventListener("change", () => { o.occlusion.arms = arms.checked; update(); });
    controls.push(field("Show arms in front of the garment", h("label", { class: "switch" }, arms, h("span"))));
  }
  const viewCtl = h("div", { class: "row wrap" },
    h("label", { class: "mute" }, "Turn preview ", h("input", { type: "range", min: -60, max: 60, value: view.yaw, oninput: (e) => { view.yaw = +e.target.value; draw(); } })),
    cat === "clothing" ? null : h("label", { class: "mute" }, "Look up/down ", h("input", { type: "range", min: -30, max: 30, value: 0, oninput: (e) => { view.pitch = +e.target.value; draw(); } })));
  const save = h("button", { class: "btn primary", type: "button", onclick: () => busy(save, async () => {
    try { const r = await api(`/dashboard/products/${p.id}/tracking`, { method: "PUT", json: cfg }); cfg = r.config; msg.replaceChildren(h("div", { class: "msg good" }, `Saved (version ${r.version}). New try-on sessions use it straight away.`)); }
    catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  }) }, "Save placement");
  const resetBtn = h("button", { class: "btn", type: "button", onclick: async () => {
    if (!(await confirmDialog("Please confirm", "Go back to the automatic placement for this model?", { ok: "Continue" }))) return;
    try { await api(`/dashboard/products/${p.id}/tracking`, { method: "DELETE" }); location.reload(); } catch (ex) { toast(ex.message); }
  } }, "Use automatic placement");
  const json = h("details", {}, h("summary", {}, "Configuration as JSON (tryon.tracking/1)"), h("pre", { class: "code" }, ""));
  json.addEventListener("toggle", () => { json.querySelector("pre").textContent = JSON.stringify(cfg, null, 2); });
  draw();
  return h("section", { class: "panel stack" },
    h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Try-on configuration"),
      h("p", { class: "hint" }, cat === "clothing" ? "Placed on a reference body (shoulders 36 cm apart). Shoppers' bodies are measured live." : "Placed on MediaPipe's reference head - the same head the tracker fits to every face.")),
    t.stored ? chip("Saved", "good") : chip("Automatic (not saved yet)", "warn")),
    h("div", { class: "place" }, h("div", { class: "stack" }, canvas, viewCtl), h("div", { class: "place-controls" }, ...controls)),
    msg, h("div", { class: "row wrap" }, save, resetBtn), json,
    t.category_info.quality === "estimated" ? h("div", { class: "msg warn" }, t.category_info.limitations.join(" ")) : null);
}

function openTest(p) {
  api(`/dashboard/products/${p.id}/test-session`, { method: "POST" }).then((r) => {
    const iframe = h("iframe", { src: r.widget_url, title: "Widget test", allow: "camera; fullscreen", style: { width: "100%", height: "100%", border: "0", borderRadius: "14px", background: "#fff" } });
    const m = h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": "Widget test", onclick: (e) => { if (e.target === m) close(); } },
      h("div", { class: "modal-card", style: { width: "min(1080px, 96vw)", height: "min(780px, 92vh)", padding: "0", overflow: "hidden" } }, iframe));
    const onMsg = (ev) => { if (ev.source === iframe.contentWindow && ev.data && ev.data.ns === "tryon-widget" && ev.data.type === "close") close(); };
    const close = () => { m.remove(); window.removeEventListener("message", onMsg); };
    window.addEventListener("message", onMsg);
    document.body.append(m);
  }, (ex) => toast(ex.message));
}

// ═══ 3D assets (all models) ═══════════════════════════════════════════════
export async function assetsView(page) {
  const cats = await categories();
  const cat = params().get("category") || "";
  const [{ items }, prods] = await Promise.all([api(`/dashboard/assets?category=${cat}`), api("/dashboard/products")]);
  const reload = () => assetsView(page);
  const files = h("input", { type: "file", multiple: true, accept: ".glb,.gltf,.bin,.png,.jpg,.jpeg,.webp,.zip" });
  const upCat = select(cats.map((c) => [c.key, c.label]), cat || "headwear");
  const unit = select([["", "Detect automatically"], ["m", "Metres"], ["cm", "Centimetres"], ["mm", "Millimetres"], ["in", "Inches"]], "");
  const out = h("div");
  const up = h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault(); out.replaceChildren();
    if (!files.files.length) return toast("Choose the model file(s).");
    const fd = new FormData();
    for (const file of files.files) fd.append("files", file, file.name);
    fd.append("category", upCat.value); if (unit.value) fd.append("unit", unit.value);
    try { const a = await busy(up.querySelector("button[type=submit]"), () => api("/dashboard/assets", { method: "POST", form: fd })); out.replaceChildren(reportBox(a.validation)); toast("Model checked and stored"); setTimeout(reload, 1200); }
    catch (ex) { out.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  } }, h("div", { class: "form-grid" }, field("Model files", files, ".glb, or .gltf + .bin + textures, or a .zip"), field("Category", upCat), field("Units", unit)), out,
  h("div", {}, h("button", { class: "btn primary", type: "submit" }, "Upload and check")));
  const productsFor = (a) => prods.items.filter((p) => p.category === (a.category || "sunglasses"));
  page.replaceChildren(
    head("3D assets", "Every model stored for your account. Models belong to your account only and are served to your widget only.",
      select([["", "All categories"], ...cats.map((c) => [c.key, c.label])], cat, { "aria-label": "Category", onchange: (e) => { location.hash = `#/assets?category=${e.target.value}`; } })),
    h("div", { class: "stats" }, stat(items.filter((a) => a.product_id).length, "Models in use"), stat(items.filter((a) => !a.product_id).length, "Not assigned"), stat(items.length, "Total models")),
    items.length ? h("div", { class: "cards" }, items.map((a) => h("article", { class: "mcard" },
      h("div", { class: "pv" }, modelCanvas(withToken(`/api/v1/dashboard/assets/${a.id}/file`))),
      h("div", { class: "meta" }, h("div", { class: "n" }, a.name || `Model ${a.id}`),
        h("div", { class: "row wrap" }, chip(catLabel(a.category)), chip(a.slot), chip(a.source === "demo_library" ? "Demo" : (a.format || "glb").toUpperCase()), h("span", { class: "mute", style: { fontSize: "12.5px" } }, bytes(a.size_bytes))),
        a.product_id ? h("div", { style: { fontSize: "13.5px" } }, "Used by ", h("a", { href: `#/product?id=${a.product_id}` }, a.product_name), " ", h("span", { class: "mono mute" }, a.product_sku))
          : h("div", { class: "msg warn", style: { padding: "6px 10px", fontSize: "13px" } }, "Not assigned to a product"),
        reportBox(a.validation),
        select([["", a.product_id ? "Move to another product…" : "Assign to a product…"], ...productsFor(a).map((p) => [p.id, `${p.name} (${p.sku})`])], "", { onchange: async (e) => {
          if (!e.target.value) return;
          try { await api(`/dashboard/assets/${a.id}/assign`, { method: "POST", json: { product_id: +e.target.value, slot: a.slot } }); toast("Model assigned"); reload(); } catch (ex) { toast(ex.message); }
        } }),
        h("button", { class: "link-btn", type: "button", onclick: async () => { if (!(await confirmDialog("Please confirm", "Delete this model?", { ok: "Continue" }))) return; try { await api(`/dashboard/assets/${a.id}`, { method: "DELETE" }); reload(); } catch (ex) { toast(ex.message); } } }, "Delete model")))))
      : h("div", { class: "empty" }, h("h3", {}, "No models yet"), h("p", {}, "Upload one below, or open a product and add its model there.")),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Upload a model"), h("p", { class: "hint" }, "Checked on upload; assign it to a product afterwards."))), up));
}

// ═══ widget settings ══════════════════════════════════════════════════════
export async function widgetView(page) {
  const { settings: cur } = await api("/dashboard/widget");
  const st = structuredClone(cur);
  const lum = (hex) => { const n = parseInt(hex.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }).reduce((a, v, i) => a + v * [0.2126, 0.7152, 0.0722][i], 0); };
  const prev = h("div", { class: "wprev" });
  const paint = () => {
    prev.className = `wprev ${st.theme === "dark" ? "dark" : ""} size-${st.modal.size}`;
    prev.style.setProperty("--brand", st.primary_color); prev.style.setProperty("--on-brand", lum(st.primary_color) > 0.45 ? "#111" : "#fff");
    prev.style.setProperty("--r", { sharp: "4px", soft: "12px", round: "22px" }[st.radius]);
    prev.style.background = st.theme !== "dark" ? st.secondary_color : "";
    prev.replaceChildren(
      h("div", { class: "wbar" }, st.logo_url ? h("img", { src: st.logo_url, alt: "" }) : h("span", {}, session.me.tenant.name), h("span", { "aria-hidden": "true" }, "✕")),
      h("div", { class: "wbody" }, h("div", { class: "wstage" }, "See it on you"),
        st.camera.allow_photo ? h("button", { class: "wbtn", type: "button", tabindex: -1 }, "Upload a photo") : null,
        st.camera.allow_live ? h("button", { class: "wbtn ghost", type: "button", tabindex: -1 }, "Use live camera") : null,
        h("div", { class: "mute", style: { fontSize: "13px", marginTop: "4px" } }, "Your product page button:"), h("button", { class: "wbtn page-btn", type: "button", tabindex: -1 }, st.button_text || "Try on")));
  };
  const color = (key, label) => {
    const t = h("input", { type: "text", value: st[key], maxlength: 7, "aria-label": `${label} (hex)`, oninput: (e) => { if (/^#[0-9a-fA-F]{6}$/.test(e.target.value)) { st[key] = e.target.value; c.value = st[key]; paint(); } } });
    const c = h("input", { type: "color", value: st[key], "aria-label": label, class: "swatch", oninput: (e) => { st[key] = e.target.value; t.value = st[key]; paint(); } });
    return field(label, h("div", { class: "row" }, c, t));
  };
  const pick = (path, opts) => { const [a, b] = path.split("."); return select(opts, b ? st[a][b] : st[a], { onchange: (e) => { if (b) st[a][b] = e.target.value; else st[a] = e.target.value; paint(); } }); };
  const toggle = (path, label) => { const [a, b] = path.split("."); const i = h("input", { type: "checkbox" }); i.checked = !!st[a][b]; i.addEventListener("change", () => { st[a][b] = i.checked; paint(); }); return h("label", { class: "row", style: { gap: "10px" } }, h("span", { class: "switch" }, i, h("span")), label); };
  const logoUrl = h("input", { type: "text", value: st.logo_url, placeholder: "https://… or upload", oninput: (e) => { st.logo_url = e.target.value.trim(); paint(); } });
  const logoFile = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/svg+xml", onchange: async () => {
    if (!logoFile.files[0]) return; const fd = new FormData(); fd.append("file", logoFile.files[0]);
    try { const r = await api("/dashboard/widget/logo", { method: "POST", form: fd }); st.logo_url = r.settings.logo_url; logoUrl.value = st.logo_url; paint(); toast("Logo uploaded"); } catch (ex) { toast(ex.message); }
  } });
  const btnText = h("input", { type: "text", value: st.button_text, maxlength: 40, oninput: (e) => { st.button_text = e.target.value; paint(); } });
  const opacity = h("input", { type: "range", min: 0, max: 0.95, step: 0.01, value: st.modal.backdrop_opacity, oninput: (e) => { st.modal.backdrop_opacity = +e.target.value; } });
  const msg = h("div");
  const save = h("button", { class: "btn primary", type: "button", onclick: () => busy(save, async () => {
    try { await api("/dashboard/widget", { method: "PUT", json: st }); msg.replaceChildren(h("div", { class: "msg good" }, "Saved. New try-on sessions use these settings straight away.")); }
    catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  }) }, "Save widget settings");
  paint();
  page.replaceChildren(head("Widget", "How the try-on window looks and behaves on your website."),
    h("div", { class: "split" },
      h("div", { class: "stack" },
        h("section", { class: "panel stack" }, h("h2", {}, "Brand"), h("div", { class: "form-grid" }, color("primary_color", "Primary colour"), color("secondary_color", "Background colour"),
          field("Button text", btnText, "Used by buttons with data-tryon-label=\"auto\""), field("Appearance", pick("theme", [["light", "Light"], ["dark", "Dark"]])),
          field("Corners", pick("radius", [["sharp", "Sharp"], ["soft", "Soft"], ["round", "Round"]])), field("Language", pick("language", [["en", "English"]])),
          h("div", { class: "full" }, field("Logo", h("div", { class: "stack" }, logoUrl, logoFile), "PNG, JPG, WebP or SVG, up to 512 KB.")))),
        h("section", { class: "panel stack" }, h("h2", {}, "Window"), h("div", { class: "form-grid" },
          field("Size on desktop", pick("modal.size", [["medium", "Medium"], ["large", "Large"], ["fullscreen", "Full screen"]])),
          field("Backdrop darkness", opacity), toggle("modal.backdrop_close", "Close when the backdrop is clicked"), toggle("mobile.fullscreen", "Full screen on phones"))),
        h("section", { class: "panel stack" }, h("h2", {}, "Camera"), h("div", { class: "form-grid" },
          field("Start with", pick("camera.default_mode", [["choose", "Let the shopper choose"], ["photo", "Photo upload"], ["live", "Live camera"]])),
          toggle("camera.allow_photo", "Allow photo upload"), toggle("camera.allow_live", "Allow the live camera"), toggle("mobile.prefer_photo_on_slow_devices", "Suggest photos on slow phones"))),
        h("section", { class: "panel stack" }, h("h2", {}, "Behaviour"), h("div", { class: "form-grid" },
          toggle("behavior.show_product_list", "Show other products to try"), toggle("behavior.same_category_only", "Only from the same category"),
          toggle("behavior.show_prices", "Show prices"), toggle("behavior.allow_snapshot", "Allow saving a picture"), toggle("behavior.show_quality_notice", "Explain estimated tracking (earrings, clothing)"))),
        msg, h("div", {}, save)),
      h("div", { class: "stack" }, h("div", { class: "mute", style: { fontSize: "13.5px" } }, "Preview"), prev)));
}

// ═══ SDK 2 section for the integration page ═══════════════════════════════
export function integrationV2(info, rerender) {
  const origin = h("input", { type: "url", placeholder: "https://your-store.example", style: { minWidth: "260px" } });
  const ids = h("input", { type: "text", placeholder: "Product IDs to check, comma separated", value: (info.product_mapping || []).slice(0, 3).map((p) => p.product_id).join(", "), style: { minWidth: "260px" } });
  const out = h("div");
  const check = h("button", { class: "btn", type: "button", onclick: () => busy(check, async () => {
    try {
      const r = await api("/dashboard/integration/check", { method: "POST", json: { origin: origin.value.trim(), product_ids: ids.value.split(",").map((s) => s.trim()).filter(Boolean) } });
      out.replaceChildren(h("ul", { class: "checks" }, r.checks.map((c) => h("li", {}, chip(c.ok ? "OK" : "Check", c.ok ? "good" : "warn"), " ", c.message))),
        Object.keys(r.products).length ? h("ul", { class: "checks" }, Object.entries(r.products).map(([k, v]) => h("li", {}, h("span", { class: "mono" }, k), " ", v.available ? chip(`ready · ${catLabel(v.category)}`, "good") : chip(v.reason, "warn"), v.message ? ` ${v.message}` : ""))) : null);
    } catch (ex) { out.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  }) }, "Test connection");
  const v2 = info.sdk_v2;
  return [
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "SDK 2 (recommended)"),
      h("p", { class: "hint" }, "One script, any category. Put the script in your pages and either mark buttons with data-tryon-product-id or call TryOn.open() from your code."))),
    copyBox(v2.script, { multiline: true }), h("div", { class: "mute" }, "A button (no JavaScript needed):"), copyBox(v2.button, { multiline: true }),
    h("div", { class: "mute" }, "Or from your own code:"), copyBox(v2.javascript, { multiline: true }),
    v2.tracking ? h("div", { class: "mute" }, "Conversion tracking (optional, shows try-on → cart → purchase in Analytics):") : null,
    v2.tracking ? copyBox(v2.tracking, { multiline: true }) : null,
    h("p", { class: "mute", style: { fontSize: "13.5px" } }, "Full contract: ", h("a", { href: v2.docs_url, target: "_blank", rel: "noopener" }, "PUBLIC_SDK_SPEC.md"), " · versions: ", h("a", { href: v2.version_url, target: "_blank", rel: "noopener" }, "versions.json"))),
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "Connection test"), h("p", { class: "hint" }, "Checks allowed domains, that the script has been seen, the trackers on this server and the product IDs you list."))),
      h("div", { class: "row wrap" }, origin, ids, check), out),
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "Product mapping"), h("p", { class: "hint" }, "The product IDs your website can open, and whether each one is ready."))),
      (info.product_mapping || []).length ? h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Product ID", "Name", "Category", "Try-on"].map((t) => h("th", {}, t)))),
        h("tbody", {}, info.product_mapping.map((p) => h("tr", {}, h("td", {}, h("span", { class: "mono" }, p.product_id)), h("td", {}, h("a", { href: `#/product?id=${p.id}` }, p.name)), h("td", {}, catLabel(p.category)),
          h("td", {}, p.available ? chip("Ready", "good") : chip(REASONS[p.reason] || p.reason, "warn"))))))) : h("p", { class: "mute" }, "No products yet."),
      h("div", {}, h("button", { class: "btn small", type: "button", onclick: rerender }, "Refresh"))),
  ];
}

// ═══ analytics ════════════════════════════════════════════════════════════
export async function analyticsView(page) {
  await categories();
  const days = +(params().get("days") || 30);
  const a = await api(`/dashboard/analytics?days=${days}`);
  const max = Math.max(1, ...a.series.map((p) => p.sessions));
  const bars = (rows, key, label) => {
    const total = rows.reduce((s, r) => s + r.sessions, 0) || 1;
    return rows.length ? h("ul", { class: "hbars" }, rows.map((r) => h("li", {}, h("span", { class: "k" }, label(r[key])), h("span", { class: "bar" }, h("i", { style: { width: `${(r.sessions / total) * 100}%` } })), h("strong", {}, String(r.sessions)))))
      : h("p", { class: "mute" }, "No sessions yet.");
  };
  page.replaceChildren(head("Analytics", "Counted from real try-on sessions on your website.",
    select([[7, "Last 7 days"], [30, "Last 30 days"], [90, "Last 90 days"]], days, { onchange: (e) => { location.hash = `#/analytics?days=${e.target.value}`; } })),
    h("div", { class: "stats" }, stat(a.sessions, "Try-on sessions"), stat(a.engaged_sessions, "Engaged sessions (3+ actions)"), stat(a.live_sessions, "Used the live camera"),
      stat(a.photo_sessions, "Used a photo"), stat(a.snapshots, "Pictures saved"), stat(`${a.avg_duration_seconds}s`, "Average time in try-on")),
    h("div", { class: "split" },
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, `Sessions per day`)),
        h("div", { class: "bars", role: "img", "aria-label": "Sessions per day" }, a.series.map((p) => h("div", { style: { height: `${(p.sessions / max) * 100}%` }, title: `${p.date}: ${p.sessions}` }))),
        h("div", { class: "bars-x" }, h("span", {}, a.series[0].date.slice(5)), h("span", {}, a.series[a.series.length - 1].date.slice(5)))),
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "By category")), bars(a.categories, "category", (k) => catLabel(k)))),
    h("div", { class: "split" },
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Devices")), bars(a.devices, "device", (k) => ({ mobile: "Phone", tablet: "Tablet", desktop: "Computer", bot: "Automated", unknown: "Unknown" }[k] || k))),
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Operating systems")), bars(a.os, "os", (k) => k))),
    funnelPanel(a.funnel, a.recommendations),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Products")),
      a.products.length ? h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Product", "Category", "Sessions", "Actions", "Pictures saved"].map((t, i) => h("th", { class: i > 1 ? "num" : "" }, t)))),
        h("tbody", {}, a.products.map((p) => h("tr", {}, h("td", {}, p.name, " ", h("span", { class: "mono mute" }, p.sku)), h("td", {}, catLabel(p.category)),
          h("td", { class: "num" }, String(p.sessions)), h("td", { class: "num" }, String(p.events)), h("td", { class: "num" }, String(p.snapshots)))))))
        : h("p", { class: "mute" }, "No try-ons yet.")),
    h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Engagement")),
      h("ul", { class: "feed" }, h("li", {}, h("span", {}, "Average actions per session"), h("strong", {}, String(a.avg_events_per_session))),
        h("li", {}, h("span", {}, "Product switches"), h("strong", {}, String(a.product_switches))),
        h("li", {}, h("span", {}, "Camera problems (blocked or unavailable)"), h("strong", {}, String(a.camera_errors))))));
}

function funnelPanel(f, rec) {
  if (!f) return h("div", { hidden: true });
  const pct = (a, b) => (b ? `${Math.round((a / b) * 1000) / 10}%` : "–");
  const steps = [["Try-on sessions", f.tryon_sessions, ""], ["Added to cart after trying on", f.add_to_cart_after_tryon, pct(f.add_to_cart_after_tryon, f.tryon_sessions)],
    ["Orders after trying on", f.purchases_after_tryon, pct(f.purchases_after_tryon, f.tryon_sessions)]];
  const top = Math.max(1, f.tryon_sessions);
  return h("section", { class: "panel stack" },
    h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "Try-on to purchase"),
      h("p", { class: "hint" }, "Shoppers who tried a product on and then added it to the cart or bought it (within 7 days, same browser)."))),
    f.tracking_installed ? h("ul", { class: "hbars" }, steps.map(([label, n, rate]) => h("li", {}, h("span", { class: "k" }, label),
      h("span", { class: "bar" }, h("i", { style: { width: `${(n / top) * 100}%` } })), h("strong", {}, `${n}${rate ? ` · ${rate}` : ""}`))))
      : h("div", { class: "msg warn" }, "Conversion tracking is not installed yet. Add TryOn.track(\"add_to_cart\", { productId }) to your cart button and TryOn.track(\"purchase\", { productIds, orderId, value, currency }) to your order confirmation page. See Website integration."),
    f.tracking_installed ? h("ul", { class: "feed" },
      h("li", {}, h("span", {}, "Revenue from orders after a try-on"), h("strong", {}, String(f.revenue_after_tryon))),
      h("li", {}, h("span", {}, "All add-to-cart events (with or without try-on)"), h("strong", {}, String(f.add_to_cart_total))),
      rec && rec.shown ? h("li", {}, h("span", {}, "AI recommendations shown / clicked"), h("strong", {}, `${rec.shown} / ${rec.clicked}`)) : null) : null);
}

export function categoryStats(counts) {
  return h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Products by category")),
    h("div", { class: "row wrap" }, (counts.by_category || []).map((c) => h("a", { class: "catcard", href: `#/products?category=${c.category}` }, h("strong", {}, String(c.products)), h("span", {}, c.label)))));
}

export { ago };
