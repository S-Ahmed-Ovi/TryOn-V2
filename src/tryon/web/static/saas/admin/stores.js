// Stores: server-side search, filter, sort and paging.
import { api, h, ago, chip } from "../core.js";
import { go, head, params } from "./console.js";
import { debounce, n, pager, table } from "../widgets.js";

export default async function stores(page) {
  const p = params();
  const state = { q: p.get("q") || "", status: p.get("status") || "", sort: p.get("sort") || "name", dir: p.get("dir") || "asc", page: +(p.get("page") || 1) };
  const q = h("input", { type: "search", placeholder: "Name, store ID, owner email or domain", value: state.q, "aria-label": "Search stores" });
  const status = h("select", { "aria-label": "Status" }, [["", "All stores"], ["active", "Active"], ["suspended", "Suspended"]].map(([v, l]) => h("option", { value: v, ...(v === state.status ? { selected: true } : {}) }, l)));
  const out = h("div", { class: "stack" });
  const push = () => { const s = new URLSearchParams(Object.entries(state).filter(([, v]) => v !== "" && v != null)); history.replaceState(null, "", `#/stores?${s}`); };
  async function load() {
    push();
    const s = new URLSearchParams({ q: state.q, status: state.status, sort: state.sort, dir: state.dir, page: state.page, per: 25 });
    const r = await api(`/admin/console/stores?${s}`);
    const cols = [
      { key: "name", label: "Store", sort: true, render: (x) => h("div", {}, h("div", { style: { fontWeight: 600 } }, x.name), h("div", { class: "mono mute" }, x.public_id)) },
      { key: "owner", label: "Owner", render: (x) => x.owner || h("span", { class: "mute" }, "—") },
      { key: "products", label: "Products", num: true, sort: true, render: (x) => n(x.products) },
      { key: "models", label: "3D models", num: true, sort: true, render: (x) => n(x.models) },
      { key: "sessions_30d", label: "Shoppers, 30 d", num: true, sort: true, render: (x) => n(x.sessions_30d) },
      { key: "live", label: "Live", num: true, render: (x) => (x.live_now ? chip(String(x.live_now), "good") : h("span", { class: "mute" }, "0")) },
      { key: "last_sync", label: "Last sync", sort: true, render: (x) => h("span", { class: "mute" }, x.website ? ago(x.last_synced_at) : "no feed") },
      { key: "status", label: "Status", sort: true, render: (x) => h("div", { class: "pill-row" }, chip(x.status === "active" ? "Active" : "Suspended", x.status === "active" ? "good" : "bad"), x.plan ? chip(x.plan) : null, x.ai_enabled ? chip("AI") : null) },
    ];
    out.replaceChildren(table(cols, r.items, { state, empty: "No store matches.", onRow: (x) => go(`stores/${x.id}`),
      onSort: (k) => { state.dir = state.sort === k && state.dir === "asc" ? "desc" : "asc"; state.sort = k; state.page = 1; load(); } }),
    pager(r.page, r.per, r.total, (pg) => { state.page = pg; load(); }));
  }
  q.addEventListener("input", debounce(() => { state.q = q.value.trim(); state.page = 1; load(); }, 300));
  status.addEventListener("change", () => { state.status = status.value; state.page = 1; load(); });
  page.replaceChildren(head("Stores", "Every merchant account. Click a store for its details and actions."), h("div", { class: "toolbar" }, q, status), out);
  await load();
}
