// Billing: invoices, payment gateways, AI provider and pricing (moved from the 3.0 admin tab; same endpoints).
import { api, h, chip, toast, busy } from "../core.js";
import { head } from "./console.js";
import { confirmDialog, formDialog, n, table } from "../widgets.js";

const money = (v, cur) => { try { return new Intl.NumberFormat("en-US", { style: "currency", currency: cur || "BDT" }).format(+v); } catch { return `${v} ${cur}`; } };

export default async function billing(page) {
  const b = await api("/admin/billing");
  const pr = b.pricing;
  const out = h("div");
  const reload = () => billing(page);
  const markPaid = async (inv) => {
    const v = await formDialog(`Mark ${inv.number} as paid`, [{ name: "note", label: "Payment reference (bank transfer, bKash number…)", max: 1000 }], { ok: "Mark paid" });
    if (!v) return;
    try { await api(`/admin/invoices/${inv.id}`, { method: "POST", json: { action: "paid", note: v.note } }); toast("Marked paid."); reload(); } catch (ex) { toast(ex.message); }
  };
  const cancel = async (inv) => {
    if (!(await confirmDialog(`Cancel ${inv.number}?`, `${inv.tenant} will no longer owe ${money(inv.amount, inv.currency)}.`, { ok: "Cancel invoice", danger: true }))) return;
    try { await api(`/admin/invoices/${inv.id}`, { method: "POST", json: { action: "void" } }); reload(); } catch (ex) { toast(ex.message); }
  };
  page.replaceChildren(head("Billing", "Invoices for AI recommendations, payment gateways and pricing."),
    h("section", { class: "panel stack" }, h("h2", {}, "Configuration"),
      h("ul", { class: "checks" },
        h("li", {}, chip(b.ai.configured || b.ai.provider === "none" ? "OK" : "Check", b.ai.configured || b.ai.provider === "none" ? "good" : "warn"), ` AI provider: ${b.ai.label}${b.ai.model ? ` (${b.ai.model})` : ""} `,
          h("button", { class: "link-btn", type: "button", onclick: async (e) => { try { const r = await busy(e.currentTarget, () => api("/admin/ai/test", { method: "POST" })); toast(r.message); } catch (ex) { toast(ex.message); } } }, "Test")),
        h("li", {}, chip("Price"), ` ${money(pr.price_per_1000, pr.currency)} per 1,000 recommendations, ${n(pr.free_per_month)} free a month, default cap ${n(pr.default_monthly_cap)}`),
        ...b.gateways.map((g) => h("li", {}, chip(g.configured ? "Ready" : "Not set up", g.configured ? "good" : ""), ` ${g.label}`)),
        h("li", {}, chip(b.email.configured ? "Ready" : "Not set up", b.email.configured ? "good" : "warn"), " Email (password reset, confirmation, team invitations)"))),
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, `AI usage · ${b.period}`), h("p", { class: "hint" }, "Invoices are made for a month after it ends.")),
      h("button", { class: "btn", type: "button", onclick: async (e) => {
        if (!(await confirmDialog(`Make the invoices for ${b.previous_period}?`, "Safe to run twice: a store already invoiced for that month is skipped.", { ok: "Make invoices" }))) return;
        try { const r = await busy(e.target, () => api("/admin/billing/generate", { method: "POST", json: { period: b.previous_period } })); out.replaceChildren(h("div", { class: "msg good" }, `${r.invoices.length} invoice(s) for ${r.period}; ${r.nothing_owed} store(s) owe nothing.`)); }
        catch (ex) { out.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
      } }, `Make invoices for ${b.previous_period}`)), out,
      table([{ key: "tenant", label: "Store" }, { key: "requests", label: "Recommendations", num: true, render: (u) => n(u.requests) }, { key: "ai_calls", label: "AI-written", num: true, render: (u) => n(u.ai_calls) },
        { key: "t", label: "Tokens in / out", num: true, render: (u) => `${n(u.tokens_in)} / ${n(u.tokens_out)}` }], b.usage, { empty: "No AI usage this month." })),
    h("section", { class: "panel stack" }, h("h2", {}, "Invoices"),
      table([{ key: "number", label: "Invoice", render: (i) => h("span", { class: "mono" }, i.number) }, { key: "tenant", label: "Store" }, { key: "period", label: "Month" },
        { key: "amount", label: "Amount", num: true, render: (i) => money(i.amount, i.currency) },
        { key: "status", label: "Status", render: (i) => chip(i.status, i.status === "paid" ? "good" : i.status === "open" ? "warn" : "") },
        { key: "a", label: "", render: (i) => (i.status === "open" ? h("div", { class: "row" }, h("button", { class: "link-btn", type: "button", onclick: () => markPaid(i) }, "Mark paid"),
          h("button", { class: "link-btn", type: "button", onclick: () => cancel(i) }, "Cancel")) : null) }], b.invoices, { empty: "No invoices yet." })));
}
