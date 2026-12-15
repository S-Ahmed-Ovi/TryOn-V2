// Messages to stores (3.2): one banner shown at the top of every merchant's workspace (maintenance, news).
import { api, h, chip, ago, toast } from "../core.js";
import { head } from "./console.js";
import { confirmDialog, formDialog, table } from "../widgets.js";

const FIELDS = (a = {}) => [
  { name: "message", label: "Message", type: "textarea", value: a.message || "", required: true, max: 500 },
  { name: "level", label: "Kind", type: "select", value: a.level || "info", options: [["info", "Information"], ["warning", "Warning (yellow)"]] },
  { name: "ends_at", label: "Stop showing it at (optional)", type: "datetime-local", value: a.ends_at ? a.ends_at.slice(0, 16) : "" },
];
const body = (v, active = true) => ({ message: v.message.trim(), level: v.level, active, ends_at: v.ends_at ? new Date(v.ends_at).toISOString() : null });

export default async function messages(page) {
  const out = h("div");
  const load = async () => {
    const { items } = await api("/admin/console/announcements");
    out.replaceChildren(table([
      { key: "message", label: "Message", render: (a) => h("div", {}, h("div", {}, a.message), h("div", { class: "mute" }, `${ago(a.created_at)}${a.ends_at ? ` · until ${new Date(a.ends_at).toLocaleString()}` : ""}`)) },
      { key: "level", label: "Kind", render: (a) => chip(a.level === "warning" ? "Warning" : "Information", a.level === "warning" ? "warn" : "") },
      { key: "showing", label: "Now", render: (a) => (a.showing ? chip("Showing", "good") : chip("Not showing")) },
      { key: "x", label: "", render: (a) => h("div", { class: "row" },
        h("button", { class: "link-btn", type: "button", onclick: async () => {
          try { await api(`/admin/console/announcements/${a.id}`, { method: "PUT", json: { message: a.message, level: a.level, ends_at: a.ends_at, active: !a.active } }); load(); }
          catch (ex) { toast(ex.message); }
        } }, a.active ? "Switch off" : "Switch on"),
        h("button", { class: "link-btn", type: "button", onclick: async () => {
          const v = await formDialog("Change the message", FIELDS(a), { ok: "Save" });
          if (!v) return;
          try { await api(`/admin/console/announcements/${a.id}`, { method: "PUT", json: body(v, a.active) }); load(); } catch (ex) { toast(ex.message); }
        } }, "Edit"),
        h("button", { class: "link-btn", type: "button", onclick: async () => {
          if (!(await confirmDialog("Delete this message?", "", { ok: "Delete", danger: true }))) return;
          try { await api(`/admin/console/announcements/${a.id}`, { method: "DELETE" }); load(); } catch (ex) { toast(ex.message); }
        } }, "Delete")) },
    ], items, { empty: "No messages yet." }));
  };
  const add = h("button", { class: "btn primary", type: "button", onclick: async () => {
    const v = await formDialog("Message to every store", FIELDS(), { ok: "Show it now", text: "It appears at the top of every merchant's workspace until you switch it off. The newest active message is shown." });
    if (!v) return;
    try { await api("/admin/console/announcements", { method: "POST", json: body(v) }); toast("Showing to every store"); load(); } catch (ex) { toast(ex.message); }
  } }, "New message");
  page.replaceChildren(head("Messages to stores", "A banner in every merchant's workspace, for maintenance windows or news.", add), out);
  await load();
}
