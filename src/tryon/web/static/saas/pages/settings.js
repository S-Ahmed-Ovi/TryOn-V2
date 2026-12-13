// Account settings, password, sign out everywhere.
import { api, session, h, toast, busy, chip } from "../core.js";
import { CATS, field, go, head } from "../shell.js";
import { confirmDialog } from "../widgets.js";

// ═══ settings ═════════════════════════════════════════════════════════════
export default async function settings(page) {
  const s = await api("/dashboard/settings");
  const name = h("input", { type: "text", value: s.tenant.name, minlength: 2, maxlength: 160 });
  const msg = h("div");
  const sells = h("div", { class: "pick" }, ...CATS.map(([k, l]) => { const i = h("input", { type: "checkbox", value: k }); i.checked = s.tenant.sells.includes(k); return h("label", {}, i, h("span", {}, l)); }));
  const row = (k, v) => h("div", { class: "row", style: { padding: "9px 0", borderTop: "1px solid var(--line)" } }, h("span", { class: "mute", style: { width: "150px" } }, k), v);
  const pwMsg = h("div");
  const cur = h("input", { type: "password", autocomplete: "current-password" });
  const nw = h("input", { type: "password", autocomplete: "new-password", minlength: 10 });
  const verified = session.me.user.email_verified !== false;
  page.replaceChildren(head("Settings"),
    h("section", { class: "panel stack" }, h("h2", {}, "Your retailer account"),
      field("Store name", name),
      field("What you sell", sells, "Used to suggest the right setup steps. You can still add products of any category."),
      msg, h("div", {}, h("button", { class: "btn primary", type: "button", onclick: async (e) => {
        try {
          const r = await busy(e.currentTarget, () => api("/dashboard/settings", { method: "PUT", json: { name: name.value, sells: [...sells.querySelectorAll("input:checked")].map((i) => i.value) } }));
          session.me.tenant.name = r.tenant.name; msg.replaceChildren(h("div", { class: "msg good" }, "Saved."));
        } catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
      } }, "Save"))),
    h("section", { class: "panel stack" }, h("h2", {}, "Sign-in and security"),
      row("Email", h("span", { class: "row wrap" }, s.user.email, verified ? chip("Confirmed", "good") : chip("Not confirmed", "warn"),
        verified ? null : h("button", { class: "link-btn", type: "button", onclick: async () => { try { const r = await api("/auth/verify/resend", { method: "POST" }); toast(r.message); } catch (ex) { toast(ex.message); } } }, "Send the link again"))),
      h("div", { class: "form-grid" }, field("Current password", cur), field("New password", nw, "At least 10 characters.")), pwMsg,
      h("div", { class: "row wrap" },
        h("button", { class: "btn", type: "button", onclick: async (e) => {
          try { const r = await busy(e.currentTarget, () => api("/auth/password", { method: "POST", json: { current_password: cur.value, new_password: nw.value } }));
            session.token = r.token; cur.value = ""; nw.value = ""; pwMsg.replaceChildren(h("div", { class: "msg good" }, "Password changed. You were signed out on your other devices.")); }
          catch (ex) { pwMsg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
        } }, "Change password"),
        h("button", { class: "btn danger", type: "button", onclick: async () => {
          if (!(await confirmDialog("Please confirm", "Sign out on every device, including this one?", { ok: "Continue", danger: true }))) return;
          try { await api("/auth/logout-all", { method: "POST" }); } catch { /* signed out anyway */ }
          session.token = null; session.me = null; go("login");
        } }, "Sign out everywhere"))),
    h("section", { class: "panel" }, h("h2", { style: { marginBottom: "10px" } }, "Details"),
      row("Tenant ID", h("span", { class: "mono" }, s.tenant.public_id)), row("Slug", h("span", { class: "mono" }, s.tenant.slug)), row("Status", chip(s.tenant.status, s.tenant.status === "active" ? "good" : "bad")),
      row("Created", h("span", {}, new Date(s.tenant.created_at).toLocaleDateString())), row("Signed in as", h("span", {}, `${s.user.email} (${s.user.role})`))));
}

