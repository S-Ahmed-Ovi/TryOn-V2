// Website integration: product feed, allowed domains, the script, API keys.
import { api, h, toast, ago, copyBox, chip, busy } from "../core.js";
import { integrationV2 } from "../catalog_views.js";
import { field, head } from "../shell.js";
import { confirmDialog } from "../widgets.js";

// ═══ website integration ══════════════════════════════════════════════════
export default async function integration(page) {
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
        h("button", { class: "btn small", type: "button", onclick: async () => { if (!(await confirmDialog("Please confirm", "Create a new secret key? The old one stops working immediately.", { ok: "Continue", danger: true }))) return; try { const r = await api("/dashboard/integration/rotate-secret", { method: "POST" }); secretOut.replaceChildren(h("div", { class: "msg warn" }, "Copy it now. You will not see it again."), copyBox(r.secret_key)); } catch (ex) { toast(ex.message); } } }, "Create new secret key")), secretOut)));
}

