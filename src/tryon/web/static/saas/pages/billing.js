// AI recommendations and billing.
import { api, session, h, toast, busy, chip } from "../core.js";
import { field, fmtMoney, hashParams, head, isOwner } from "../shell.js";
import { confirmDialog } from "../widgets.js";

// ═══ AI recommendations & billing ═════════════════════════════════════════
export default async function billing(page) {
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
          h("button", { class: "btn danger", type: "button", onclick: async (e) => { const b = e.currentTarget; if (await confirmDialog("Switch AI recommendations off?", "They stop immediately; charges stop too.", { ok: "Switch off", danger: true })) save(b, { enabled: false, explanations: expl.checked, monthly_cap: cap.value === "" ? null : +cap.value }); } }, "Switch off"))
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

