// Plan catalogue (3.2): the plans the platform offers. Public plans appear on the landing page with a "Contact us"
// button; "Apply" on a store's page copies a plan's limits to that store.
import { api, h, chip, toast } from "../core.js";
import { head } from "./console.js";
import { confirmDialog, formDialog, n, table } from "../widgets.js";

const FIELDS = (p = {}) => [
  { name: "name", label: "Name", value: p.name || "", required: true, max: 80 },
  { name: "key", label: "Short key (letters, digits, - and _)", value: p.key || "", required: true, max: 40, help: "Used in links and on the contact form, e.g. growth." },
  { name: "tagline", label: "One line under the name", value: p.tagline || "", max: 200 },
  { name: "features", label: "What is included (one per line)", type: "textarea", value: (p.features || []).join("\n") },
  { name: "price_label", label: "Price text on the landing page", value: p.price_label || "Contact us", max: 80, help: "Shown instead of a price, e.g. \"Contact us\"." },
  { name: "monthly_sessions", label: "Shopper sessions per month (empty = unlimited)", type: "number", value: p.monthly_sessions ?? "", min: 0 },
  { name: "monthly_live_minutes", label: "Live-camera minutes per month (empty = unlimited)", type: "number", value: p.monthly_live_minutes ?? "", min: 0 },
  { name: "requests_per_second", label: "Requests per second (empty = server default)", type: "number", value: p.requests_per_second ?? "", min: 1 },
  { name: "browser_tracking", label: "Camera tracked in the shopper's browser", type: "select", value: p.browser_tracking || "inherit",
    options: [["inherit", "Server default"], ["on", "On"], ["off", "Off"]] },
  { name: "public", label: "Show on the landing page", type: "select", value: String(p.public ?? true), options: [["true", "Yes"], ["false", "No"]] },
  { name: "highlighted", label: "Highlight it (\"Most popular\")", type: "select", value: String(p.highlighted ?? false), options: [["false", "No"], ["true", "Yes"]] },
  { name: "sort", label: "Order (smaller first)", type: "number", value: p.sort ?? 0 },
];
const body = (v) => ({
  name: v.name.trim(), key: v.key.trim().toLowerCase(), tagline: v.tagline, features: v.features.split("\n").map((s) => s.trim()).filter(Boolean),
  price_label: v.price_label || "Contact us", browser_tracking: v.browser_tracking, public: v.public === "true", highlighted: v.highlighted === "true",
  sort: +v.sort || 0, active: true,
  ...Object.fromEntries(["monthly_sessions", "monthly_live_minutes", "requests_per_second"].map((k) => [k, v[k] === "" ? null : +v[k]])),
});

export default async function catalog(page) {
  const out = h("div");
  const load = async () => {
    const { items } = await api("/admin/console/plan-catalog");
    out.replaceChildren(table([
      { key: "name", label: "Plan", render: (p) => h("div", {}, h("div", { style: { fontWeight: 600 } }, p.name, " ", p.highlighted ? chip("Highlighted", "good") : null),
        h("div", { class: "mute" }, p.tagline || p.key)) },
      { key: "sessions", label: "Sessions / month", render: (p) => (p.monthly_sessions == null ? "Unlimited" : n(p.monthly_sessions)) },
      { key: "live", label: "Live minutes", render: (p) => (p.monthly_live_minutes == null ? "Unlimited" : n(p.monthly_live_minutes)) },
      { key: "public", label: "Landing page", render: (p) => (p.public ? chip("Shown", "good") : chip("Hidden")) },
      { key: "stores", label: "Stores", render: (p) => n(p.stores || 0) },
      { key: "a", label: "", render: (p) => h("div", { class: "row" },
        h("button", { class: "link-btn", type: "button", onclick: async () => {
          const v = await formDialog(`Change ${p.name}`, FIELDS(p), { ok: "Save plan", text: "Stores already on this plan keep their limits; apply the plan again on a store to copy the new limits." });
          if (!v) return;
          try { await api(`/admin/console/plan-catalog/${p.id}`, { method: "PUT", json: body(v) }); toast("Plan saved"); load(); } catch (ex) { toast(ex.message); }
        } }, "Edit"),
        h("button", { class: "link-btn", type: "button", onclick: async () => {
          if (!(await confirmDialog(`Delete ${p.name}?`, "Stores keep the limits they have now. The plan disappears from the landing page.", { ok: "Delete plan", danger: true }))) return;
          try { await api(`/admin/console/plan-catalog/${p.id}`, { method: "DELETE" }); toast("Plan deleted"); load(); } catch (ex) { toast(ex.message); }
        } }, "Delete")) },
    ], items, { empty: "No plans yet." }));
  };
  const add = h("button", { class: "btn primary", type: "button", onclick: async () => {
    const v = await formDialog("New plan", FIELDS(), { ok: "Create plan" });
    if (!v) return;
    try { await api("/admin/console/plan-catalog", { method: "POST", json: body(v) }); toast("Plan created"); load(); } catch (ex) { toast(ex.message); }
  } }, "New plan");
  page.replaceChildren(head("Plan catalogue", "The plans you offer. Shown plans appear on the landing page with a \"Contact us\" button; apply a plan to a store from the store's page.", add), out);
  await load();
}
