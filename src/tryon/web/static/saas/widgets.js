// TryOn 3.1: small UI pieces shared by the merchant workspace and the admin console. In-page dialogs (never the browser's
// prompt/confirm), inline-SVG charts (no chart library), usage bars, skeletons, sortable tables and paging.
import { h } from "../js/ui.js";

// ── formatting ──
export const n = (v) => (v == null ? "—" : Number(v).toLocaleString("en-US"));
export const pct = (v) => (v == null ? "—" : `${Math.round(v)}%`);
export function dur(sec) {
  if (sec == null) return "—";
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60), s = sec % 60;
  return m < 60 ? `${m}m ${String(s).padStart(2, "0")}s` : `${Math.floor(m / 60)}h ${m % 60}m`;
}
export const dateShort = (iso) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
export const timeShort = (iso) => new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
export const dateTime = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");
export function debounce(fn, ms = 250) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

// ── dialogs ──
function openDialog(build) {
  return new Promise((resolve) => {
    const dlg = h("dialog", { class: "dlg" });
    const done = (v) => { dlg.close(); dlg.remove(); resolve(v); };
    dlg.append(build(done));
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); done(null); });
    document.body.append(dlg);
    dlg.showModal();
    const first = dlg.querySelector("input, textarea, select, button.primary");
    if (first) first.focus();
  });
}

/** Ask yes/no. Resolves true or false. */
export function confirmDialog(title, text, { ok = "OK", danger = false } = {}) {
  return openDialog((done) => h("form", { method: "dialog", onsubmit: (e) => { e.preventDefault(); done(true); } },
    h("h3", {}, title), text ? h("p", { class: "mute" }, text) : null,
    h("div", { class: "actions" }, h("button", { class: "btn", type: "button", onclick: () => done(false) }, "Cancel"),
      h("button", { class: danger ? "btn danger" : "btn primary", type: "submit" }, ok)))).then(Boolean);
}

/** A small form in a dialog. fields: [{name, label, type, value, required, help, options}]. Resolves the values or null. */
export function formDialog(title, fields, { ok = "Save", text = "", danger = false } = {}) {
  return openDialog((done) => {
    const form = h("form", { onsubmit: (e) => { e.preventDefault(); if (!form.reportValidity()) return; done(Object.fromEntries(new FormData(form))); } },
      h("h3", {}, title), text ? h("p", { class: "mute" }, text) : null,
      ...fields.map((f) => {
        const input = f.type === "select"
          ? h("select", { name: f.name }, f.options.map(([v, l]) => h("option", { value: v, ...(String(f.value) === String(v) ? { selected: true } : {}) }, l)))
          : f.type === "textarea" ? h("textarea", { name: f.name, rows: 3, required: f.required, maxlength: f.max }, f.value || "")
            : h("input", { name: f.name, type: f.type || "text", value: f.value ?? "", required: f.required, min: f.min, max: f.maxv, maxlength: f.max, placeholder: f.placeholder || "" });
        return h("div", { class: "field" }, h("label", {}, f.label), input, f.help ? h("p", { class: "help" }, f.help) : null);
      }),
      h("div", { class: "actions" }, h("button", { class: "btn", type: "button", onclick: () => done(null) }, "Cancel"),
        h("button", { class: danger ? "btn danger" : "btn primary", type: "submit" }, ok)));
    return form;
  });
}

/** Show something to copy (a link, a key) in a dialog. */
export function showDialog(title, body) {
  return openDialog((done) => h("form", { onsubmit: (e) => { e.preventDefault(); done(true); } }, h("h3", {}, title), body,
    h("div", { class: "actions" }, h("button", { class: "btn primary", type: "submit" }, "Done"))));
}

// ── charts ──
/** Line/area chart of one or two series over labelled points. series: [{values, cls}] ("b" = second colour). */
export function lineChart(labels, series, { height = 180, width = 640, format = n } = {}) {
  const pad = { l: 36, r: 8, t: 10, b: 22 };
  const max = Math.max(1, ...series.flatMap((s) => s.values));
  const top = Math.max(4, niceMax(max));
  const X = (i) => pad.l + (labels.length < 2 ? 0 : (i * (width - pad.l - pad.r)) / (labels.length - 1));
  const Y = (v) => pad.t + (1 - v / top) * (height - pad.t - pad.b);
  const svg = h("svg:svg", { class: "chart", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `Chart, highest value ${format(max)}` });
  for (const g of [0, 0.5, 1]) {
    const y = Y(top * g);
    svg.append(h("svg:line", { class: "grid", x1: pad.l, x2: width - pad.r, y1: y, y2: y }), h("svg:text", { class: "axis", x: pad.l - 6, y: y + 4, "text-anchor": "end" }, format(Math.round(top * g))));
  }
  const step = Math.max(1, Math.ceil(labels.length / 7));
  labels.forEach((l, i) => { if (i % step === 0 || i === labels.length - 1) svg.append(h("svg:text", { class: "axis", x: X(i), y: height - 4, "text-anchor": "middle" }, l)); });
  series.forEach((s, k) => {
    const pts = s.values.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`);
    if (k === 0 && pts.length > 1) svg.append(h("svg:path", { class: "area", d: `M${X(0)},${Y(0)} L${pts.join(" L")} L${X(s.values.length - 1)},${Y(0)} Z` }));
    svg.append(h("svg:polyline", { class: `line ${s.cls || ""}`, points: pts.join(" ") }));
    s.values.forEach((v, i) => svg.append(h("svg:circle", { class: "dot", cx: X(i), cy: Y(v), r: 0 }, h("svg:title", {}, `${labels[i]}: ${format(v)}`))));
  });
  // invisible hover targets with a native tooltip per point
  labels.forEach((l, i) => svg.append(h("svg:rect", { x: X(i) - 8, y: pad.t, width: 16, height: height - pad.t - pad.b, fill: "transparent" },
    h("svg:title", {}, `${l}: ${series.map((s) => format(s.values[i])).join(" / ")}`))));
  return svg;
}

export function sparkline(values, { width = 120, height = 34 } = {}) {
  const max = Math.max(1, ...values);
  const X = (i) => (values.length < 2 ? 0 : (i * width) / (values.length - 1));
  const Y = (v) => 2 + (1 - v / max) * (height - 4);
  const pts = values.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ");
  return h("svg:svg", { class: "chart spark", viewBox: `0 0 ${width} ${height}`, preserveAspectRatio: "none", "aria-hidden": "true" },
    h("svg:polyline", { class: "line", points: pts }));
}

function niceMax(v) {
  const p = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((x) => x >= v) || v;
}

/** Horizontal bars: [[label, value], ...]. */
export function hbars(rows, { format = n } = {}) {
  const max = Math.max(1, ...rows.map((r) => r[1]));
  return h("ul", { class: "hbars" }, rows.map(([l, v]) => h("li", {}, h("span", {}, l), h("span", { class: "bar" }, h("i", { style: { width: `${(100 * v) / max}%` } })), h("strong", {}, format(v)))));
}

/** A plan usage bar with a warning at 80 % and a clear state at the limit. */
export function usageBar(used, limit, { unit = "", label = "" } = {}) {
  const p = limit ? Math.min(100, (100 * used) / limit) : 0;
  const state = !limit ? "" : used >= limit ? "reached" : used >= 0.8 * limit ? "near" : "";
  return h("div", { class: `usage ${state}` }, label ? h("div", { class: "meta" }, h("span", {}, label)) : null,
    h("div", { class: "track", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": limit || 0, "aria-valuenow": used }, h("i", { style: { width: `${limit ? p : 0}%` } })),
    h("div", { class: "meta" }, h("span", {}, h("strong", {}, n(used)), ` ${unit}`), h("span", {}, limit ? `of ${n(limit)} · ${Math.round(p)}%` : "no limit")));
}

export const kpi = (label, value, delta, cls = "") => h("div", { class: `kpi ${cls}` }, h("div", { class: "l" }, label), h("div", { class: "v" }, value), delta ? h("div", { class: `d ${delta.cls || ""}` }, delta.text) : h("div", { class: "d" }, " "));

/** "+12 vs yesterday" style delta. */
export function delta(now, before, unit = "vs yesterday") {
  if (before == null) return null;
  const d = now - before;
  return { text: `${d > 0 ? "+" : ""}${n(d)} ${unit}`, cls: d > 0 ? "up" : d < 0 ? "down" : "" };
}

// ── skeletons ──
export function skeleton(kind = "page") {
  if (kind === "page") return h("div", { class: "page", "aria-busy": "true" }, h("div", { class: "sk h1" }), h("div", { class: "kpis" }, [1, 2, 3, 4].map(() => h("div", { class: "sk card" }))), h("div", { class: "sk block" }));
  return h("div", { class: "stack", "aria-busy": "true" }, [1, 2, 3, 4, 5].map(() => h("div", { class: "sk line" })));
}

// ── tables ──
/** A sortable table. cols: [{key, label, num, sort (bool), render(row)}]; state: {sort, dir}; onSort(key). */
export function table(cols, rows, { state = {}, onSort = null, onRow = null, empty = "Nothing to show." } = {}) {
  if (!rows.length) return h("div", { class: "empty" }, h("p", {}, empty));
  const th = (c) => {
    const sortable = c.sort && onSort;
    const aria = state.sort === c.key ? (state.dir === "desc" ? "descending" : "ascending") : null;
    return h("th", { class: `${c.num ? "num" : ""} ${sortable ? "sort" : ""}`, ...(aria ? { "aria-sort": aria } : {}), ...(sortable ? { tabindex: 0, onclick: () => onSort(c.key), onkeydown: (e) => { if (e.key === "Enter") onSort(c.key); } } : {}) }, c.label);
  };
  return h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, cols.map(th))),
    h("tbody", {}, rows.map((r) => h("tr", { class: onRow ? "click" : "", ...(onRow ? { onclick: (e) => { if (!e.target.closest("button, a")) onRow(r); } } : {}) },
      cols.map((c) => h("td", { class: c.num ? "num" : "" }, c.render ? c.render(r) : r[c.key] ?? "")))))));
}

export function pager(page, per, total, go) {
  const last = Math.max(1, Math.ceil(total / per));
  return h("div", { class: "pager" }, h("span", {}, `${n(total)} result${total === 1 ? "" : "s"} · page ${page} of ${last}`),
    h("button", { class: "btn small", type: "button", disabled: page <= 1, onclick: () => go(page - 1) }, "Previous"),
    h("button", { class: "btn small", type: "button", disabled: page >= last, onclick: () => go(page + 1) }, "Next"));
}
