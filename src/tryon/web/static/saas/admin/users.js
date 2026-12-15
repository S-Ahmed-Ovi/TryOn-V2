// Users: everyone with a dashboard login. Reset link and sign out everywhere, with in-page dialogs.
import { api, h, ago, chip, copyBox, toast } from "../core.js";
import { head, params } from "./console.js";
import { confirmDialog, debounce, pager, showDialog, table } from "../widgets.js";

export default async function users(page) {
  const state = { q: params().get("q") || "", page: 1 };
  const q = h("input", { type: "search", placeholder: "Email, name or store", value: state.q, "aria-label": "Search people" });
  const out = h("div", { class: "stack" });
  async function load() {
    const r = await api(`/admin/console/users?${new URLSearchParams({ q: state.q, page: state.page, per: 50 })}`);
    const cols = [
      { key: "email", label: "Person", render: (u) => h("div", {}, h("div", { style: { fontWeight: 600 } }, u.email), u.name ? h("div", { class: "mute" }, u.name) : null) },
      { key: "store", label: "Store", render: (u) => (u.store_id ? h("a", { href: `#/stores/${u.store_id}` }, u.store) : h("span", { class: "mute" }, "—")) },
      { key: "role", label: "Role", render: (u) => h("div", { class: "pill-row" }, u.role ? chip(u.role === "owner" ? "Owner" : "Member") : null, u.is_platform_admin ? chip("Platform admin", "warn") : null) },
      { key: "last", label: "Last sign-in", render: (u) => h("span", { class: "mute" }, u.last_login_at ? ago(u.last_login_at) : "never") },
      { key: "a", label: "", render: (u) => h("div", { class: "row" },
        h("button", { class: "link-btn", type: "button", onclick: async () => {
          try { const r2 = await api(`/admin/console/users/${u.user_id}/reset-link`, { method: "POST" });
            showDialog(`Reset link for ${r2.email}`, h("div", { class: "stack" }, h("p", { class: "mute" }, `Works once, for ${r2.valid_hours} hour. Send it to them yourself.`), copyBox(r2.link))); }
          catch (ex) { toast(ex.message); }
        } }, "Reset link"),
        h("button", { class: "link-btn", type: "button", onclick: async () => {
          if (!(await confirmDialog(`New password for ${u.email}?`, "A strong password is made and shown once. Use it when someone is locked out and email is not set up. The person is signed out everywhere.", { ok: "Make a new password" }))) return;
          try { const r2 = await api(`/admin/console/users/${u.user_id}/set-password`, { method: "POST", json: {} });
            showDialog(`New password for ${r2.email}`, h("div", { class: "stack" }, h("p", { class: "mute" }, r2.message), copyBox(r2.password))); }
          catch (ex) { toast(ex.message); }
        } }, "Set password"),
        h("button", { class: "link-btn", type: "button", onclick: async () => {
          if (!(await confirmDialog(`Sign ${u.email} out everywhere?`, "Every dashboard session of this person ends now. They can sign in again.", { ok: "Sign out everywhere", danger: true }))) return;
          try { await api(`/admin/console/users/${u.user_id}/sign-out`, { method: "POST" }); toast("Signed out everywhere."); } catch (ex) { toast(ex.message); }
        } }, "Sign out")) },
    ];
    out.replaceChildren(table(cols, r.items, { empty: "Nobody matches." }), pager(r.page, r.per, r.total, (pg) => { state.page = pg; load(); }));
  }
  q.addEventListener("input", debounce(() => { state.q = q.value.trim(); state.page = 1; load(); }, 300));
  page.replaceChildren(head("Users", "Everyone who can sign in to a store's dashboard."), h("div", { class: "toolbar" }, q), out);
  await load();
}
