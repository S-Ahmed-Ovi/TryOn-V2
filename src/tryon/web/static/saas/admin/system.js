// System: live cameras, models, database and pool, API latency and errors (last hour), CPU and memory, storage, version,
// uptime, the event writer's queue and the tracking process. Refreshes every 10 s while the tab is visible.
import { api, h, chip } from "../core.js";
import { every, head } from "./console.js";
import { kpi, n } from "../widgets.js";

const mb = (b) => (b == null ? "—" : b > 1073741824 ? `${(b / 1073741824).toFixed(1)} GB` : `${Math.round(b / 1048576)} MB`);
const up = (s) => (s > 86400 ? `${Math.floor(s / 86400)} d ${Math.floor((s % 86400) / 3600)} h` : s > 3600 ? `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min` : `${Math.floor(s / 60)} min`);
const ok = (good, text) => chip(text, good ? "good" : "bad");

export default async function system(page) {
  const body = h("div", { class: "stack-l" });
  const stamp = h("span", { class: "mute", style: { fontSize: "13px" } });
  async function load() {
    const d = await api("/admin/system");
    const lp = d.live.this_process || { capacity: 0, in_use: 0, waiting: 0, by_store: {} };
    const tp = d.live.tracking_process;
    const tl = tp && !tp.error ? tp.live : null;
    const inUse = lp.in_use + (tl ? tl.in_use : 0), cap = lp.capacity + (tl ? tl.capacity : 0), waiting = lp.waiting + (tl ? tl.waiting : 0);
    const w = d.event_writer || {};
    const api_ = d.api || {};
    const pool = d.database.pool || {};
    const row = (k, v) => [h("dt", {}, k), h("dd", {}, v)];
    body.replaceChildren(
      h("div", { class: "kpis" },
        kpi("Live cameras on the server", `${inUse} / ${cap}`, { text: waiting ? `${waiting} waiting in line` : `browser tracking default: ${d.live.browser_tracking_default}` }, "accent"),
        kpi("Shopper API p95", api_.shopper && api_.shopper.p95_ms != null ? `${api_.shopper.p95_ms} ms` : "—", { text: api_.shopper ? `${n(api_.shopper.requests)} requests, ${n(api_.shopper.errors_5xx)} errors` : "" }),
        kpi("Dashboard API p95", api_.dashboard && api_.dashboard.p95_ms != null ? `${api_.dashboard.p95_ms} ms` : "—", { text: api_.dashboard ? `${n(api_.dashboard.requests)} requests` : "" }),
        kpi("Event queue", n(w.queued), { text: `${n(w.dropped)} dropped · ${n(w.failed)} failed`, cls: w.dropped || w.failed ? "down" : "" }),
        kpi("Process CPU", d.process.cpu_percent == null ? "…" : `${d.process.cpu_percent}%`, { text: `${mb(d.process.rss_bytes)} memory · load ${d.process.load_average ? d.process.load_average.join(" ") : "—"}` })),
      h("div", { class: "grid2" },
        h("section", { class: "panel stack" }, h("h2", {}, "Health"), h("dl", { class: "dl" },
          ...row("Version", `${d.version} (${d.env})`), ...row("Up for", up(d.uptime_seconds)),
          ...row("Face model", ok(d.models.face, d.models.face ? "loaded" : "missing")), ...row("Live face tracking", ok(d.models.live_face, d.models.live_face ? "ready" : "missing")),
          ...row("Body (pose) model", ok(d.models.pose, d.models.pose ? "loaded" : "not installed")),
          ...row("Tracking process", tp == null ? h("span", { class: "mute" }, "not configured (TRYON_TRACKING_URL)") : tp.error ? ok(false, tp.error) : ok(true, `up ${up(tp.uptime_seconds)} · pid ${tp.process.pid}`)),
          ...row("Event writer", ok(w.running, w.running ? `running · ${n(w.written)} written · last batch ${w.last_flush_ms} ms` : "stopped")),
          w.last_error ? row("Last writer error", h("span", { class: "mono" }, w.last_error)) : [])),
        h("section", { class: "panel stack" }, h("h2", {}, "Database and storage"), h("dl", { class: "dl" },
          ...row("Database size", mb(d.database.size_bytes)), ...row("Connections", n(d.database.connections)),
          ...row("Pool (API process)", pool.size != null ? `${pool.checked_out} in use of ${pool.size} (+${pool.overflow} overflow) · ${d.threads} threads` : JSON.stringify(pool)),
          ...row("Storage folder", mb(d.storage.folder_bytes)),
          ...row("Disk", d.storage.disk ? `${mb(d.storage.disk.free_bytes)} free of ${mb(d.storage.disk.total_bytes)}` : "—"),
          ...row("Caches", Object.entries(d.caches).map(([k, v]) => `${k} ${v.items}`).join(" · "))))),
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "API, last hour"), h("p", { class: "hint" }, "Measured inside this process (no extra service)."))),
        h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Group", "Requests", "Per second", "p50", "p95", "p99", "5xx", "Error rate"].map((t, i) => h("th", { class: i ? "num" : "" }, t)))),
          h("tbody", {}, Object.entries(api_).map(([g, v]) => h("tr", {}, h("td", {}, g), h("td", { class: "num" }, n(v.requests)), h("td", { class: "num" }, v.per_second),
            h("td", { class: "num" }, v.p50_ms == null ? "—" : `${v.p50_ms} ms`), h("td", { class: "num" }, v.p95_ms == null ? "—" : `${v.p95_ms} ms`), h("td", { class: "num" }, v.p99_ms == null ? "—" : `${v.p99_ms} ms`),
            h("td", { class: "num" }, n(v.errors_5xx)), h("td", { class: "num" }, `${(100 * v.error_rate).toFixed(2)}%`))))))),
      h("section", { class: "panel stack" }, h("h2", {}, "Live cameras by store"),
        Object.keys({ ...lp.by_store, ...(tl ? tl.by_store : {}) }).length
          ? h("ul", { class: "checks" }, Object.entries({ ...lp.by_store }).concat(tl ? Object.entries(tl.by_store) : []).map(([k, v]) => h("li", {}, h("a", { href: `#/stores/${k}` }, `Store ${k}`), `: ${v} camera${v === 1 ? "" : "s"}`)))
          : h("p", { class: "mute" }, "No live camera on the server right now.")));
    stamp.textContent = `Updated ${new Date().toLocaleTimeString()} · every 10 s while this tab is visible`;
  }
  page.replaceChildren(head("System", "The health of this TryOn server.", stamp), body);
  await load();
  every(10000, () => load().catch(() => { stamp.textContent = "Could not refresh. Trying again in 10 s."; }));
}
