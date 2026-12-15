// Stores: the approval queue (3.2.1), server-side search, filter, sort and paging. Clicking a store opens its details in a side
// panel (like OneChat's workspace drawer); #/stores/<id> still opens them as a page.
import { api, h, ago, chip, copyBox, toast } from "../core.js";
import { go, head, params } from "./console.js";
import { confirmDialog, debounce, formDialog, n, pager, showDialog, table } from "../widgets.js";

export default async function stores(page) {
  const p = params();
  const state = { q: p.get("q") || "", status: p.get("status") || "", sort: p.get("sort") || "name", dir: p.get("dir") || "asc", page: +(p.get("page") || 1) };
  const q = h("input", { type: "search", placeholder: "Name, store ID, owner email or domain", value: state.q, "aria-label": "Search stores" });
  const status = h("select", { "aria-label": "Status" }, [["", "All stores"], ["pending", "Waiting for approval"], ["active", "Active"], ["suspended", "Suspended or not approved"]].map(([v, l]) => h("option", { value: v, ...(v === state.status ? { selected: true } : {}) }, l)));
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
      { key: "status", label: "Status", sort: true, render: (x) => h("div", { class: "pill-row" }, statusChip(x.status), x.plan ? chip(x.plan) : null, x.ai_enabled ? chip("AI") : null) },
    ];
    out.replaceChildren(table(cols, r.items, { state, empty: "No store matches.", onRow: (x) => openDrawer(x.id, load),
      onSort: (k) => { state.dir = state.sort === k && state.dir === "asc" ? "desc" : "asc"; state.sort = k; state.page = 1; load(); } }),
    pager(r.page, r.per, r.total, (pg) => { state.page = pg; load(); }));
  }
  q.addEventListener("input", debounce(() => { state.q = q.value.trim(); state.page = 1; load(); }, 300));
  status.addEventListener("change", () => { state.status = status.value; state.page = 1; load(); });
  const create = h("button", { class: "btn primary", type: "button", onclick: async () => {          // 3.2
    const { items: plans } = await api("/admin/console/plan-catalog");
    const v = await formDialog("Create a store", [
      { name: "store_name", label: "Store name", required: true, max: 120 },
      { name: "email", label: "Owner's email", type: "email", required: true, max: 255 },
      { name: "owner_name", label: "Owner's name (optional)", max: 120 },
      { name: "plan_key", label: "Plan", type: "select", value: "", options: [["", "No plan (platform defaults)"], ...plans.map((p) => [p.key, p.name])] }],
    { ok: "Create store", text: "Makes the store and its owner's account. You get a temporary password to give them." });
    if (!v) return;
    try {
      const r = await api("/admin/console/stores", { method: "POST", json: v });
      await showDialog(`${r.store} is ready`, h("div", { class: "stack" }, h("p", { class: "mute" }, r.message),
        h("div", {}, h("div", { class: "mute" }, "Sign in at"), copyBox(r.sign_in_url)), h("div", {}, h("div", { class: "mute" }, "Email"), copyBox(r.email)),
        h("div", {}, h("div", { class: "mute" }, "Temporary password"), copyBox(r.temporary_password))));
      go(`stores/${r.store_id}`);
    } catch (ex) { toast(ex.message); }
  } }, "Create a store");
  const queue = h("div");
  const loadQueue = async () => {
    const r = await api("/admin/console/stores?status=pending&sort=created&dir=asc&per=50");
    queue.replaceChildren(...(r.items.length ? [h("section", { class: "panel stack queue" },
      h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, `Waiting for approval (${r.total})`),
        h("p", { class: "hint" }, "New stores can sign in and set up; the try-on works on their website once you approve them."))),
      h("ul", { class: "queue-list" }, r.items.map((x) => h("li", {},
        h("div", { class: "grow" }, h("button", { class: "link-btn", type: "button", style: { fontWeight: 600 }, onclick: () => openDrawer(x.id, refresh) }, x.name),
          h("div", { class: "mute" }, `${x.owner || "no owner"} · signed up ${ago(x.created_at)} · ${n(x.products)} products`)),
        h("button", { class: "btn small primary", type: "button", onclick: () => approve(x, refresh) }, "Approve"),
        h("button", { class: "btn small", type: "button", onclick: () => reject(x, refresh) }, "Don't approve")))))] : []));
  };
  const refresh = () => { loadQueue(); load(); };
  page.replaceChildren(head("Stores", "Every merchant account. Click a store to see its details and actions.", create), queue, h("div", { class: "toolbar" }, q, status), out);
  await Promise.all([loadQueue(), load()]);
}

export const statusChip = (st) => chip({ active: "Active", pending: "Waiting", suspended: "Suspended", rejected: "Not approved" }[st] || st,
  { active: "good", pending: "warn" }[st] || "bad");

export async function approve(x, done) {
  if (!(await confirmDialog(`Approve ${x.name}?`, "The try-on starts working on their website at once.", { ok: "Approve" }))) return;
  try { await api(`/admin/console/stores/${x.id}/status`, { method: "POST", json: { status: "active", reason: "" } }); toast(`${x.name} approved.`); done(); }
  catch (ex) { toast(ex.message); }
}

export async function reject(x, done) {
  const v = await formDialog(`Don't approve ${x.name}?`, [{ name: "reason", label: "Reason (the store sees it when they sign in)", type: "textarea", required: true, max: 255 }],
    { ok: "Don't approve", danger: true, text: "They can still sign in and see the reason. You can approve them later." });
  if (!v) return;
  try { await api(`/admin/console/stores/${x.id}/status`, { method: "POST", json: { status: "rejected", reason: v.reason } }); toast("Saved."); done(); }
  catch (ex) { toast(ex.message); }
}

// ── side panel with the store's details (the store page, rendered in a drawer) ──
function openDrawer(id, onChange) {
  document.querySelector(".drawer-wrap")?.remove();
  const body = h("div", { class: "drawer-body" });
  const close = () => { wrap.remove(); document.removeEventListener("keydown", esc); onChange && onChange(); };
  const esc = (e) => { if (e.key === "Escape") close(); };
  const wrap = h("div", { class: "drawer-wrap", onclick: (e) => { if (e.target === wrap) close(); } },
    h("aside", { class: "drawer", role: "dialog", "aria-modal": "true", "aria-label": "Store details" },
      h("div", { class: "drawer-top" }, h("a", { class: "btn small", href: `#/stores/${id}` }, "Open as a page"),
        h("button", { class: "btn small", type: "button", onclick: close, "aria-label": "Close" }, "Close")), body));
  document.addEventListener("keydown", esc);
  document.body.append(wrap);
  import("./store.js").then((m) => m.default(body, String(id), { inDrawer: true })).catch((ex) => body.replaceChildren(h("div", { class: "msg bad" }, ex.message)));
}
