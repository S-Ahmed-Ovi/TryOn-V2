// Security log: every sign-in, password change, key, AI, billing and admin action, with filters and paging.
import { api, h } from "../core.js";
import { head, params } from "./console.js";
import { dateTime, debounce, pager, table } from "../widgets.js";

export default async function audit(page) {
  const p = params();
  const state = { store: p.get("store") || "", user: "", action: "", since: "", until: "", page: 1 };
  const user = h("input", { type: "search", placeholder: "Person (email)", "aria-label": "Person" });
  const action = h("select", { "aria-label": "Action" }, h("option", { value: "" }, "All actions"));
  const since = h("input", { type: "date", "aria-label": "From" }), until = h("input", { type: "date", "aria-label": "Until" });
  const store = h("select", { "aria-label": "Store" }, h("option", { value: "" }, "All stores"));
  const out = h("div", { class: "stack" });
  let filled = false;
  async function load() {
    const r = await api(`/admin/console/audit?${new URLSearchParams(Object.entries(state).filter(([, v]) => v !== ""))}`);
    if (!filled) {
      filled = true;
      const groups = [...new Set(r.actions.map((a) => a.split(".")[0]))];
      groups.forEach((g) => action.append(h("option", { value: `${g}.` }, `${g}.*`)));
      r.actions.forEach((a) => action.append(h("option", { value: a }, a)));
      const stores = await api("/admin/console/stores?per=100&sort=name");
      stores.items.forEach((s) => store.append(h("option", { value: String(s.id), ...(String(s.id) === state.store ? { selected: true } : {}) }, s.name)));
    }
    out.replaceChildren(table([
      { key: "at", label: "When", render: (a) => h("span", { class: "mute", style: { whiteSpace: "nowrap" } }, dateTime(a.at)) },
      { key: "action", label: "Action", render: (a) => h("span", { class: "mono" }, a.action) },
      { key: "store", label: "Store", render: (a) => (a.store_id ? h("a", { href: `#/stores/${a.store_id}` }, a.store) : h("span", { class: "mute" }, "platform")) },
      { key: "user", label: "By" },
      { key: "ip", label: "IP", render: (a) => h("span", { class: "mono mute" }, a.ip) },
      { key: "detail", label: "Detail", render: (a) => (a.detail ? h("span", { class: "mono mute", style: { fontSize: "12px" } }, JSON.stringify(a.detail).slice(0, 140)) : "") },
    ], r.items, { empty: "Nothing matches these filters." }), pager(r.page, r.per, r.total, (pg) => { state.page = pg; load(); }));
  }
  const set = (k, el, ev = "change") => el.addEventListener(ev, debounce(() => { state[k] = el.value.trim(); state.page = 1; load(); }, 250));
  set("user", user, "input"); set("action", action); set("since", since); set("until", until); set("store", store);
  page.replaceChildren(head("Security log", "Sign-ins, passwords, keys, AI, billing and every admin action."),
    h("div", { class: "toolbar" }, store, user, action, h("label", { class: "row", style: { gap: "6px", fontSize: "13.5px" } }, "From", since), h("label", { class: "row", style: { gap: "6px", fontSize: "13.5px" } }, "to", until)), out);
  await load();
}
