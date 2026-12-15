// Team: who can open this store's dashboard. The owner adds colleagues (3.2.1: a temporary password, shown once, to pass on),
// changes roles and removes people.
import { api, session, h, toast, ago, chip, copyBox, busy } from "../core.js";
import { head } from "../shell.js";
import { confirmDialog, formDialog, showDialog, table } from "../widgets.js";

export default async function team(page) {
  const t = await api("/dashboard/team");
  const reload = () => team(page);
  const linkDialog = (r, who) => showDialog(`Send this link to ${who}`, h("div", { class: "stack" },
    h("p", { class: "mute" }, `Send it to them yourself (TryOn sends no email). It works once, for ${r.valid_hours} hour${r.valid_hours === 1 ? "" : "s"}. They choose their password with it, then sign in.`),
    copyBox(r.link)));
  const add = async (e) => {
    const v = await formDialog("Add a team member", [
      { name: "email", label: "Email", type: "email", required: true, max: 255 },
      { name: "name", label: "Name (optional)", max: 160 },
      { name: "role", label: "Role", type: "select", value: "member", options: t.roles.map((r) => [r.key, `${r.label}: ${r.help}`]) }], { ok: "Add" });
    if (!v) return;
    try {
      const r = await busy(e.target, () => api("/dashboard/team", { method: "POST", json: v }));
      await showDialog(`${v.email} can sign in now`, h("div", { class: "stack" },
        h("p", { class: "mute" }, "Give them these yourself (TryOn sends no email). The password is shown only now; they can change it under Settings."),
        h("div", {}, h("div", { class: "mute" }, "Sign in at"), copyBox(r.sign_in_url)), h("div", {}, h("div", { class: "mute" }, "Email"), copyBox(v.email)),
        h("div", {}, h("div", { class: "mute" }, "Temporary password"), copyBox(r.temporary_password))));
      reload();
    }
    catch (ex) { toast(ex.message); }
  };
  const cols = [
    { key: "email", label: "Person", render: (m) => h("div", {}, h("div", { style: { fontWeight: 600 } }, m.name || m.email, m.you ? h("span", { class: "mute" }, " (you)") : null), m.name ? h("div", { class: "mute" }, m.email) : null) },
    { key: "role", label: "Role", render: (m) => chip(m.role === "owner" ? "Owner" : "Member", m.role === "owner" ? "good" : "") },
    { key: "last", label: "Last sign-in", render: (m) => (m.invited ? chip("Invited", "warn") : h("span", { class: "mute" }, ago(m.last_login_at))) },
    { key: "actions", label: "", render: (m) => (!t.can_edit || m.you ? null : h("div", { class: "row" },
      h("button", { class: "link-btn", type: "button", onclick: async () => {
        const v = await formDialog(`Role of ${m.email}`, [{ name: "role", label: "Role", type: "select", value: m.role, options: t.roles.map((r) => [r.key, `${r.label}: ${r.help}`]) }]);
        if (!v || v.role === m.role) return;
        try { await api(`/dashboard/team/${m.user_id}`, { method: "PATCH", json: v }); toast("Role changed. They need to sign in again."); reload(); } catch (ex) { toast(ex.message); }
      } }, "Change role"),
      m.invited ? h("button", { class: "link-btn", type: "button", onclick: async () => { try { linkDialog(await api(`/dashboard/team/${m.user_id}/link`, { method: "POST" }), m.email); } catch (ex) { toast(ex.message); } } }, "New link") : null,
      h("button", { class: "link-btn", type: "button", style: { color: "var(--bad)" }, onclick: async () => {
        if (!(await confirmDialog(`Remove ${m.email}?`, "They can no longer open this dashboard. You can add them again later.", { ok: "Remove", danger: true }))) return;
        try { await api(`/dashboard/team/${m.user_id}`, { method: "DELETE" }); reload(); } catch (ex) { toast(ex.message); }
      } }, "Remove"))) },
  ];
  page.replaceChildren(head("Team", "Who can open this store's dashboard.", t.can_edit ? h("button", { class: "btn primary", type: "button", onclick: add }, "Add a team member") : null),
    table(cols, t.members),
    h("section", { class: "panel stack" }, h("h2", {}, "Roles"), h("ul", { class: "checks" }, t.roles.map((r) => h("li", {}, h("strong", {}, r.label), ` · ${r.help}`))),
      t.can_edit ? null : h("p", { class: "mute" }, session.me.view_as ? "Read-only view." : "Only an owner can change the team.")));
}
