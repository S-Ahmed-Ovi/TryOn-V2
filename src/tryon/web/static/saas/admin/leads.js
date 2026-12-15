// Contact requests (3.2): what visitors sent from the landing page's "Contact us" form.
import { api, h, chip, ago, toast } from "../core.js";
import { head } from "./console.js";
import { formDialog, pager, table } from "../widgets.js";

const LABEL = { new: ["New", "warn"], contacted: ["Contacted", "good"], closed: ["Closed", ""] };

export default async function leads(page) {
  const state = { status: "new", page: 1 };
  const out = h("div", { class: "stack" });
  const tabs = h("div", { class: "row wrap" });
  const load = async () => {
    const r = await api(`/admin/console/leads?${new URLSearchParams({ status: state.status, page: state.page, per: 50 })}`);
    tabs.replaceChildren(...[["new", `New (${r.new})`], ["contacted", "Contacted"], ["closed", "Closed"], ["", "All"]].map(([k, l]) =>
      h("button", { class: `btn small${state.status === k ? " primary" : ""}`, type: "button", onclick: () => { state.status = k; state.page = 1; load(); } }, l)));
    out.replaceChildren(table([
      { key: "who", label: "Who", render: (c) => h("div", {}, h("div", { style: { fontWeight: 600 } }, c.name, c.company ? ` · ${c.company}` : ""),
        h("a", { href: `mailto:${c.email}` }, c.email), c.phone ? h("div", { class: "mute" }, c.phone) : null,
        c.website ? h("div", { class: "mute" }, c.website) : null) },
      { key: "msg", label: "Message", render: (c) => h("div", {}, c.plan_key ? chip(`Plan: ${c.plan_key}`) : null, h("div", { style: { whiteSpace: "pre-wrap", maxWidth: "420px" } }, c.message || "—"),
        c.note ? h("div", { class: "mute" }, `Note: ${c.note}`) : null) },
      { key: "when", label: "Sent", render: (c) => h("span", { class: "mute" }, ago(c.created_at)) },
      { key: "st", label: "Status", render: (c) => chip(...LABEL[c.status]) },
      { key: "a", label: "", render: (c) => h("button", { class: "link-btn", type: "button", onclick: async () => {
        const v = await formDialog(`Update ${c.name}`, [
          { name: "status", label: "Status", type: "select", value: c.status, options: [["new", "New"], ["contacted", "Contacted"], ["closed", "Closed"]] },
          { name: "note", label: "Note (only you see it)", type: "textarea", value: c.note, max: 500 }], { ok: "Save" });
        if (!v) return;
        try { await api(`/admin/console/leads/${c.id}`, { method: "PATCH", json: v }); load(); } catch (ex) { toast(ex.message); }
      } }, "Update") },
    ], r.items, { empty: "Nothing here." }), pager(r.page, r.per, r.total, (pg) => { state.page = pg; load(); }));
  };
  page.replaceChildren(head("Contact requests", "Sent from the \"Contact us\" form on the landing page. To set someone up, use Stores → Create a store."), tabs, out);
  await load();
}
