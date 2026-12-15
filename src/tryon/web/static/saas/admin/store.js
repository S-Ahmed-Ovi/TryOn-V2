// One store: owner and team, website and domains, catalogue, usage against the plan, 30 days of activity, AI usage and
// recent security-log rows. Actions (all audited): suspend / activate with a reason, plan limits, reset links, sign out
// everywhere, and a read-only "view as store".
import { api, session, h, ago, chip, copyBox, toast, busy } from "../core.js";
import { head } from "./console.js";
import { confirmDialog, dateShort, dateTime, formDialog, kpi, lineChart, n, showDialog, table, usageBar } from "../widgets.js";

const CATS = { sunglasses: "Sunglasses", headwear: "Caps & hats", earrings: "Earrings", clothing: "Clothing", unknown: "Uncategorised" };
const num = (v) => (v === "" || v == null ? null : Math.max(0, Math.round(+v)));

export default async function store(page, id, { inDrawer = false } = {}) {
  const d = await api(`/admin/console/stores/${id}`);
  const s = d.store, u = d.usage, L = d.limits;
  const reload = () => store(page, id, { inDrawer });

  const setStatus = async (e) => {
    const btn = e.currentTarget;
    if (s.status === "active") {
      const v = await formDialog(`Suspend ${s.name}?`, [{ name: "reason", label: "Reason (the store sees it when they sign in; kept in the security log)", type: "textarea", required: true, max: 255 }],
        { ok: "Suspend", danger: true, text: "The store's dashboard and its try-on stop working until you activate it again." });
      if (!v) return;
      try { await busy(btn, () => api(`/admin/console/stores/${id}/status`, { method: "POST", json: { status: "suspended", reason: v.reason } })); toast("Suspended."); reload(); } catch (ex) { toast(ex.message); }
    } else {
      const word = s.status === "suspended" ? "Activate" : "Approve";
      if (!(await confirmDialog(`${word} ${s.name}?`, "The dashboard and the try-on work at once.", { ok: word }))) return;
      try { await busy(btn, () => api(`/admin/console/stores/${id}/status`, { method: "POST", json: { status: "active", reason: "" } })); toast(`${word}d.`); reload(); } catch (ex) { toast(ex.message); }
    }
  };
  const notApprove = async (e) => {                             // 3.2.1: a waiting store that is not approved
    const v = await formDialog(`Don't approve ${s.name}?`, [{ name: "reason", label: "Reason (the store sees it when they sign in)", type: "textarea", required: true, max: 255 }],
      { ok: "Don't approve", danger: true });
    if (!v) return;
    try { await busy(e.currentTarget, () => api(`/admin/console/stores/${id}/status`, { method: "POST", json: { status: "rejected", reason: v.reason } })); toast("Saved."); reload(); } catch (ex) { toast(ex.message); }
  };
  const editLimits = async () => {
    const v = await formDialog(`Plan and limits · ${s.name}`, [
      { name: "plan_name", label: "Plan name", value: L.plan_name, max: 40, placeholder: "e.g. Starter" },
      { name: "monthly_sessions", label: "Shopper sessions per month", type: "number", value: L.monthly_sessions ?? "", min: 0, help: "Empty = no limit. The store is warned at 80 % and when it is reached; shoppers are never blocked." },
      { name: "monthly_live_minutes", label: "Live-camera minutes per month", type: "number", value: L.monthly_live_minutes ?? "", min: 0, help: "Empty = no limit (shown to the store, not enforced)." },
      { name: "live_share_pct", label: "Share of the server's live cameras (%)", type: "number", value: L.live_share_pct ?? "", min: 1, maxv: 100, help: `Empty = platform default (${d.defaults.live_share_pct} %).` },
      { name: "requests_per_second", label: "Requests per second (SDK + widget)", type: "number", value: L.requests_per_second ?? "", min: 1, help: `Empty = platform default (${d.defaults.requests_per_second}).` },
      { name: "browser_tracking", label: "Live camera tracked in the shopper's browser", type: "select", value: L.browser_tracking,
        options: [["inherit", `Platform default (${d.defaults.browser_tracking})`], ["on", "On"], ["off", "Off (the server tracks)"]] },
      { name: "ai_monthly_cap", label: "AI recommendations cap per month", type: "number", value: s.ai.monthly_cap ?? "", min: 0, help: "Empty = the platform's default cap." },
      { name: "note", label: "Note (admins only)", type: "textarea", value: L.note, max: 500 }], { ok: "Save limits" });
    if (!v) return;
    try {
      await api(`/admin/console/stores/${id}/limits`, { method: "PUT", json: { plan_name: v.plan_name.trim(), monthly_sessions: num(v.monthly_sessions),
        monthly_live_minutes: num(v.monthly_live_minutes), live_share_pct: num(v.live_share_pct), requests_per_second: num(v.requests_per_second),
        browser_tracking: v.browser_tracking, note: v.note, change_ai_cap: true, ai_monthly_cap: num(v.ai_monthly_cap) } });
      toast("Limits saved."); reload();
    } catch (ex) { toast(ex.message); }
  };
  const signOut = async (e) => {
    if (!(await confirmDialog(`Sign everyone at ${s.name} out?`, "Every dashboard session of every team member ends now.", { ok: "Sign everyone out", danger: true }))) return;
    try { const r = await busy(e.target, () => api(`/admin/console/stores/${id}/sign-out`, { method: "POST" })); toast(`${r.signed_out} person(s) signed out.`); reload(); } catch (ex) { toast(ex.message); }
  };
  const viewAs = async () => {
    if (!(await confirmDialog(`View ${s.name} as the store sees it?`, "Read-only, for 30 minutes, written to the security log. Nothing can be changed in this view.", { ok: "Open read-only view" }))) return;
    try {
      const r = await api(`/admin/console/stores/${id}/view-as`, { method: "POST" });
      try { sessionStorage.setItem("tryon_admin_token", session.token); } catch { /* blocked */ }
      session.token = r.token; session.me = null;
      location.href = "/app#/home";
    } catch (ex) { toast(ex.message); }
  };
  const applyPlan = async () => {                                  // 3.2: copy a plan from the catalogue to this store
    const { items } = await api("/admin/console/plan-catalog");
    if (!items.length) return toast("There are no plans yet. Create them under Plan catalogue.");
    const v = await formDialog(`Apply a plan · ${s.name}`, [{ name: "plan_key", label: "Plan", type: "select", value: items[0].key,
      options: items.map((p) => [p.key, `${p.name} · ${p.monthly_sessions == null ? "unlimited" : n(p.monthly_sessions)} sessions`]) }],
    { ok: "Apply plan", text: "Copies the plan's limits to this store. You can still adjust them under Plan and limits." });
    if (!v) return;
    try { await api(`/admin/console/stores/${id}/apply-plan`, { method: "POST", json: v }); toast("Plan applied."); reload(); } catch (ex) { toast(ex.message); }
  };
  const setPassword = async (m) => {
    if (!(await confirmDialog(`New password for ${m.email}?`, "A strong password is made and shown once. The person is signed out everywhere.", { ok: "Make a new password" }))) return;
    try { const r = await api(`/admin/console/users/${m.user_id}/set-password`, { method: "POST", json: {} });
      showDialog(`New password for ${r.email}`, h("div", { class: "stack" }, h("p", { class: "mute" }, r.message), copyBox(r.password))); }
    catch (ex) { toast(ex.message); }
  };
  const resetLink = async (m) => {
    try { const r = await api(`/admin/console/users/${m.user_id}/reset-link`, { method: "POST" });
      showDialog(`Reset link for ${r.email}`, h("div", { class: "stack" }, h("p", { class: "mute" }, `Works once, for ${r.valid_hours} hour.`), copyBox(r.link))); }
    catch (ex) { toast(ex.message); }
  };

  const site = d.website;
  page.replaceChildren(...[
    inDrawer ? null : h("div", { class: "topbar" }, h("span", { class: "crumbs" }, h("a", { href: "#/stores" }, "Stores"), " / ", s.name)),
    head(s.name, `${s.public_id} · since ${new Date(s.created_at).toLocaleDateString()}${s.sells.length ? ` · sells ${s.sells.map((c) => CATS[c] || c).join(", ")}` : ""}`,
      chip({ active: "Active", pending: "Waiting for approval", suspended: "Suspended", rejected: "Not approved" }[s.status] || s.status,
        { active: "good", pending: "warn" }[s.status] || "bad"),
      h("button", { class: "btn small", type: "button", onclick: viewAs }, "View as store"),
      h("button", { class: "btn small", type: "button", onclick: applyPlan }, "Apply a plan"),
      h("button", { class: "btn small", type: "button", onclick: editLimits }, "Plan and limits"),
      h("button", { class: "btn small", type: "button", onclick: signOut }, "Sign everyone out"),
      h("button", { class: `btn small ${s.status === "active" ? "danger" : "primary"}`, type: "button", onclick: setStatus },
        { active: "Suspend", suspended: "Activate" }[s.status] || "Approve"),
      s.status === "pending" ? h("button", { class: "btn small", type: "button", onclick: notApprove }, "Don't approve") : null),
    s.status === "pending" ? h("div", { class: "banner warn" }, h("strong", {}, "Waiting for approval"), h("span", { class: "grow" }, `Signed up ${dateTime(s.created_at)}. The try-on does not work on their website until you approve the store.`)) : null,
    s.status === "suspended" || s.status === "rejected" ? h("div", { class: "banner bad" }, h("strong", {}, s.status === "rejected" ? "Not approved" : "Suspended"), h("span", { class: "grow" }, `${s.status_reason || "No reason given."} · ${dateTime(s.status_changed_at)}`)) : null,
    h("div", { class: "kpis" },
      kpi("Shoppers this month", n(u.sessions), { text: u.sessions_limit ? `${Math.round(u.sessions_pct)}% of ${n(u.sessions_limit)}` : "no limit" }),
      kpi("Live-camera minutes", n(u.live_minutes), { text: u.live_minutes_limit ? `of ${n(u.live_minutes_limit)}` : "no limit" }),
      kpi("Live cameras now", n(u.live_now), null, "accent"),
      kpi("Products", n(d.catalogue.reduce((a, c) => a + c.products, 0)), { text: `${n(d.catalogue.reduce((a, c) => a + c.with_model, 0))} ready to try on` }),
      kpi("AI recommendations", s.ai.enabled ? "On" : "Off", { text: s.ai.enabled ? `cap ${s.ai.monthly_cap == null ? "default" : n(s.ai.monthly_cap)}` : "not switched on" })),
    h("div", { class: "grid2" },
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Last 30 days"),
        h("div", { class: "legend", style: { marginTop: "6px" } }, h("span", {}, h("i"), "shoppers"), h("span", {}, h("i", { class: "b" }), "added to cart after a try-on")))),
      lineChart(d.activity.map((x) => dateShort(x.date)), [{ values: d.activity.map((x) => x.sessions) }, { values: d.activity.map((x) => x.add_to_cart), cls: "b" }])),
      h("section", { class: "panel stack" }, h("h2", {}, "Plan usage"), h("p", { class: "hint" }, `${L.plan_name ? `${L.plan_name} · ` : ""}${u.period}`),
        usageBar(u.sessions, u.sessions_limit, { unit: "shopper sessions", label: "Shopper sessions" }),
        usageBar(u.live_minutes, u.live_minutes_limit, { unit: "minutes", label: "Live camera" }),
        h("dl", { class: "dl" }, h("dt", {}, "Camera share"), h("dd", {}, L.live_share_pct ? `${L.live_share_pct} %` : `default (${d.defaults.live_share_pct} %)`),
          h("dt", {}, "Requests/s"), h("dd", {}, L.requests_per_second ? n(L.requests_per_second) : `default (${d.defaults.requests_per_second})`),
          h("dt", {}, "Browser tracking"), h("dd", {}, L.browser_tracking === "inherit" ? `default (${d.defaults.browser_tracking})` : L.browser_tracking),
          L.note ? h("dt", {}, "Note") : null, L.note ? h("dd", {}, L.note) : null))),
    h("section", { class: "panel stack" }, h("h2", {}, "Owner and team"),
      table([{ key: "email", label: "Person", render: (m) => h("div", {}, h("strong", {}, m.email), m.name ? h("div", { class: "mute" }, m.name) : null) },
        { key: "role", label: "Role", render: (m) => h("div", { class: "pill-row" }, chip(m.role === "owner" ? "Owner" : "Member"), m.is_platform_admin ? chip("Platform admin", "warn") : null, m.locked ? chip("Locked", "bad") : null) },
        { key: "l", label: "Last sign-in", render: (m) => h("span", { class: "mute" }, m.last_login_at ? ago(m.last_login_at) : "never") },
        { key: "a", label: "", render: (m) => h("div", { class: "row" }, h("button", { class: "link-btn", type: "button", onclick: () => resetLink(m) }, "Reset link"),
          h("button", { class: "link-btn", type: "button", onclick: () => setPassword(m) }, "Set password")) }], d.team, { empty: "No team members." })),
    h("div", { class: "grid2" },
      h("section", { class: "panel stack" }, h("h2", {}, "Website and keys"),
        site ? h("dl", { class: "dl" }, h("dt", {}, "Website"), h("dd", {}, h("a", { href: site.url, target: "_blank", rel: "noopener" }, site.url)),
          h("dt", {}, "Feed"), h("dd", {}, chip(site.status, site.status === "connected" ? "good" : site.status === "error" ? "bad" : "warn"), ` last sync ${ago(site.last_synced_at)}`),
          h("dt", {}, "Script seen"), h("dd", {}, site.sdk_last_seen_at ? ago(site.sdk_last_seen_at) : "never"),
          site.last_error ? h("dt", {}, "Last error") : null, site.last_error ? h("dd", { class: "mute" }, site.last_error) : null) : h("p", { class: "mute" }, "No product feed connected."),
        h("div", {}, h("div", { class: "mute", style: { fontSize: "13px", marginBottom: "4px" } }, "Allowed domains"),
          d.domains.length ? h("div", { class: "pill-row" }, d.domains.map((x) => chip(x.domain, x.status === "active" ? "good" : ""))) : h("span", { class: "mute" }, "none")),
        ...d.keys.map((k) => h("div", {}, h("div", { class: "mute", style: { fontSize: "13px", marginBottom: "4px" } }, `Public key · ${k.status} · used ${k.last_used_at ? ago(k.last_used_at) : "never"}`), copyBox(k.public_key)))),
      h("section", { class: "panel stack" }, h("h2", {}, "Products and models"),
        table([{ key: "category", label: "Category", render: (c) => CATS[c.category] || c.category }, { key: "products", label: "Products", num: true, render: (c) => n(c.products) },
          { key: "published", label: "Published", num: true, render: (c) => n(c.published) }, { key: "with_model", label: "With a model", num: true, render: (c) => n(c.with_model) }], d.catalogue, { empty: "No products yet." }),
        h("h3", { style: { font: "600 14px var(--sans)", marginTop: "6px" } }, "AI usage"),
        table([{ key: "period", label: "Month" }, { key: "requests", label: "Recommendations", num: true, render: (a) => n(a.requests) }, { key: "ai_calls", label: "AI-written", num: true, render: (a) => n(a.ai_calls) },
          { key: "t", label: "Tokens in / out", num: true, render: (a) => `${n(a.tokens_in)} / ${n(a.tokens_out)}` }], d.ai_usage, { empty: "No AI usage." }))),
    h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("h2", {}, "Recent security log"), h("a", { class: "btn small", href: `#/audit?store=${id}` }, "Full log")),
      table([{ key: "at", label: "When", render: (a) => h("span", { class: "mute" }, dateTime(a.at)) }, { key: "action", label: "Action", render: (a) => h("span", { class: "mono" }, a.action) },
        { key: "user", label: "By" }, { key: "ip", label: "IP", render: (a) => h("span", { class: "mono mute" }, a.ip) }], d.audit, { empty: "Nothing logged yet." }))].filter(Boolean));
}
