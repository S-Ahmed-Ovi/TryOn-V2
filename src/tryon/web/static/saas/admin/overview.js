// Overview: stores, shoppers today / 7 days, live cameras against the cap, errors, and what needs attention.
import { api, h } from "../core.js";
import { head } from "./console.js";
import { dateShort, kpi, lineChart, n } from "../widgets.js";

export default async function overview(page) {
  const d = await api("/admin/console/overview");
  const live = d.live;
  const sh = d.api.shopper || {};
  page.replaceChildren(head("Overview", `All stores on this TryOn installation. Days end at midnight ${d.timezone}.`),
    ...(d.stores.pending ? [h("div", { class: "banner warn" }, h("strong", {}, `${d.stores.pending} new store(s) waiting for your approval`),
      h("span", { class: "grow" }, "Their try-on starts working once you approve them."), h("a", { class: "btn small primary", href: "#/stores" }, "Review"))] : []),
    ...(d.new_contact_requests ? [h("div", { class: "banner warn" }, h("strong", {}, `${d.new_contact_requests} new contact request(s)`),
      h("span", { class: "grow" }, "from the landing page."), h("a", { class: "btn small", href: "#/leads" }, "Open"))] : []),
    h("div", { class: "kpis" },
      kpi("Stores", n(d.stores.total), { text: `${n(d.stores.active)} active · ${n(d.stores.pending || 0)} waiting · ${n(d.stores.suspended)} suspended` }),
      kpi("Shoppers today", n(d.shoppers.today), { text: `${n(d.shoppers.tryons_today)} tried something on` }),
      kpi("Shoppers, 7 days", n(d.shoppers.last_7_days)),
      kpi("Live cameras now", `${n(live.in_use)} / ${n(live.capacity)}`, { text: live.waiting ? `${live.waiting} waiting` : "server slots in use" }, "accent"),
      kpi("Errors, last hour", n(d.errors_last_hour), { text: sh.p95_ms != null ? `shopper API p95 ${sh.p95_ms} ms` : "no shopper traffic", cls: d.errors_last_hour ? "down" : "" })),
    h("div", { class: "grid2" },
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Shoppers, 14 days"),
        h("div", { class: "legend", style: { marginTop: "6px" } }, h("span", {}, h("i"), "sessions"), h("span", {}, h("i", { class: "b" }), "added to cart after a try-on")))),
      lineChart(d.series.map((x) => dateShort(x.date)), [{ values: d.series.map((x) => x.sessions) }, { values: d.series.map((x) => x.add_to_cart), cls: "b" }])),
      h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Needs attention"), h("p", { class: "hint" }, d.attention.length ? `${d.attention.length} item${d.attention.length === 1 ? "" : "s"}` : "Nothing right now."))),
        d.attention.length ? attnList(d.attention) : h("div", { class: "empty" }, h("p", {}, "Every store is active, synchronised, has models and is within its plan.")))),
    h("div", { class: "stats" }, h("div", { class: "stat" }, h("div", { class: "v" }, n(d.users)), h("div", { class: "l" }, "People with a dashboard")),
      h("div", { class: "stat" }, h("div", { class: "v" }, n(d.products)), h("div", { class: "l" }, "Products")),
      h("div", { class: "stat" }, h("div", { class: "v" }, n(d.models)), h("div", { class: "l" }, "3D models in use"))));
}

function attnList(items) {
  const ul = h("ul", { class: "attn" });
  const draw = (all) => {
    ul.replaceChildren(...(all ? items : items.slice(0, 10)).map((a) => h("li", {}, h("span", { class: `sev ${a.severity}` }),
      h("span", {}, h("a", { href: `#/stores/${a.store_id}` }, a.store), h("span", { class: "mute" }, ` · ${a.text}`)), h("a", { class: "btn small", href: `#/stores/${a.store_id}` }, "Open"))));
    if (!all && items.length > 10) ul.append(h("li", { style: { gridTemplateColumns: "1fr" } }, h("button", { class: "link-btn", type: "button", onclick: () => draw(true) }, `Show all ${items.length}`)));
  };
  draw(false);
  return ul;
}
