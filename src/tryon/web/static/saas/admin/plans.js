// Plans and usage: per store, this month's shopper sessions, live-camera minutes and AI calls against the limits.
import { api, h, chip, toast } from "../core.js";
import { go, head } from "./console.js";
import { formDialog, n, table, usageBar } from "../widgets.js";

const num = (v) => (v === "" || v == null ? null : Math.max(0, Math.round(+v)));

export default async function plans(page) {
  const d = await api("/admin/console/plans");
  const quick = async (x) => {
    const v = await formDialog(`Limits · ${x.store}`, [
      { name: "plan_name", label: "Plan name", value: x.limits.plan_name, max: 40 },
      { name: "monthly_sessions", label: "Shopper sessions per month (empty = no limit)", type: "number", value: x.limits.monthly_sessions ?? "", min: 0 },
      { name: "monthly_live_minutes", label: "Live-camera minutes per month (empty = no limit)", type: "number", value: x.limits.monthly_live_minutes ?? "", min: 0 },
      { name: "ai_monthly_cap", label: "AI recommendations cap (empty = default)", type: "number", value: x.ai.cap === d.defaults.ai_monthly_cap ? "" : x.ai.cap, min: 0 }], { ok: "Save" });
    if (!v) return;
    try {
      await api(`/admin/console/stores/${x.store_id}/limits`, { method: "PUT", json: { ...x.limits, plan_name: v.plan_name.trim(), monthly_sessions: num(v.monthly_sessions),
        monthly_live_minutes: num(v.monthly_live_minutes), change_ai_cap: true, ai_monthly_cap: num(v.ai_monthly_cap) } });
      toast("Saved."); plans(page);
    } catch (ex) { toast(ex.message); }
  };
  const cols = [
    { key: "store", label: "Store", render: (x) => h("div", {}, h("a", { href: `#/stores/${x.store_id}`, style: { fontWeight: 600 } }, x.store), h("div", { class: "pill-row", style: { marginTop: "3px" } }, x.limits.plan_name ? chip(x.limits.plan_name) : h("span", { class: "mute" }, "no plan"), x.status !== "active" ? chip("Suspended", "bad") : null)) },
    { key: "sessions", label: "Shopper sessions", render: (x) => h("div", { style: { minWidth: "190px" } }, usageBar(x.sessions, x.limits.monthly_sessions)) },
    { key: "live", label: "Live minutes (server / browser)", render: (x) => h("div", { style: { minWidth: "190px" } }, usageBar(x.live_minutes, x.limits.monthly_live_minutes),
      h("div", { class: "mute", style: { fontSize: "12px" } }, `${n(x.live_minutes_server)} / ${n(x.live_minutes_browser)}`)) },
    { key: "ai", label: "AI recommendations", render: (x) => (x.ai.enabled ? h("div", { style: { minWidth: "170px" } }, usageBar(x.ai.requests, x.ai.cap)) : h("span", { class: "mute" }, "off")) },
    { key: "a", label: "", render: (x) => h("button", { class: "link-btn", type: "button", onclick: () => quick(x) }, "Edit") },
  ];
  page.replaceChildren(head("Plans and usage", `${d.period}. Limits warn the store at 80 % and at the limit; shoppers are never blocked by a plan limit.`),
    table(cols, d.items, { empty: "No stores yet.", onRow: (x) => go(`stores/${x.store_id}`) }),
    h("p", { class: "mute", style: { fontSize: "13.5px" } }, `Defaults for stores without their own values: ${d.defaults.live_share_pct} % of the live cameras, ${d.defaults.requests_per_second} requests per second, browser tracking ${d.defaults.browser_tracking}, AI cap ${n(d.defaults.ai_monthly_cap)} a month (settings in .env).`));
}
