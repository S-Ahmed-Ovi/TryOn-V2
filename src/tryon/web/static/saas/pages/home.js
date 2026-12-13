// Home: today at the store, the last 7 days, plan usage, set-up steps and the latest shoppers.
import { api, session, h, toast, ago, chip, copyBox } from "../core.js";
import { head } from "../shell.js";
import { delta, dateShort, kpi, lineChart, n, usageBar } from "../widgets.js";

const greeting = () => { const hr = new Date().getHours(); return hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening"; };

export default async function home(page) {
  const [d, st, o, recent] = await Promise.all([api("/dashboard/home"), api("/dashboard/status"), api("/dashboard/overview"),
    api("/dashboard/shoppers?limit=10")]);
  const me = session.me;
  const verify = me.user.email_verified === false && !me.view_as ? h("div", { class: "banner warn" }, h("span", { class: "grow" }, `Please confirm your email address (${me.user.email}). We sent you a link.`),
    h("button", { class: "link-btn", type: "button", onclick: async () => { try { const r = await api("/auth/verify/resend", { method: "POST" }); toast(r.message); } catch (ex) { toast(ex.message); } } }, "Send it again")) : null;
  const p = d.plan;
  const planBanner = p.state === "reached" ? h("div", { class: "banner bad" }, h("strong", {}, "Plan limit reached."), h("span", { class: "grow" }, p.message))
    : p.state === "near" ? h("div", { class: "banner warn" }, h("strong", {}, "Almost at your plan limit."), h("span", { class: "grow" }, p.message)) : null;
  const t = d.today, y = d.yesterday;

  const nextIdx = st.steps.findIndex((s) => !s.done);
  const target = { store: "integration", sync: "products", models: "assets", script: "integration", tryon: "integration" };
  const setup = nextIdx === -1 ? null : h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Finish setting up"),
    h("p", { class: "hint" }, `${st.steps.filter((s) => s.done).length} of ${st.steps.length} done. Your shoppers can try products on once these are done.`))),
  h("div", { class: "steps" }, st.steps.map((s, i) => h("div", { class: `step ${s.done ? "done" : i === nextIdx ? "next" : ""}` },
    h("span", { class: "dot" }, s.done ? "✓" : String(i + 1)), h("span", { class: "t" }, s.label),
    s.done ? h("span") : h("a", { class: "btn small", href: `#/${target[s.key]}` }, i === nextIdx ? "Do this next" : "Open")))));

  const store = o.store;
  const website = h("section", { class: "panel stack" }, h("h2", {}, "Your website"),
    store ? h("div", { class: "stack" }, h("div", { class: "row wrap" }, h("strong", {}, store.store_name),
      chip(store.status === "connected" ? "Connected" : store.status === "error" ? "Connection problem" : "Not tested yet", store.status === "connected" ? "good" : store.status === "error" ? "bad" : "warn")),
    h("a", { href: store.store_url, target: "_blank", rel: "noopener" }, store.store_url), store.last_error ? h("div", { class: "msg bad" }, store.last_error) : null)
      : h("p", { class: "mute" }, "No product feed connected (optional)."),
    h("div", {}, h("div", { class: "mute", style: { fontSize: "13px", marginBottom: "4px" } }, "Store ID"), copyBox(o.tenant.public_id)),
    h("div", { class: "row wrap" }, h("span", { class: "mute" }, `${n(o.counts.products)} products · ${n(o.counts.with_model)} with a 3D model`), h("a", { href: "#/products" }, "Products")));

  const week = h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Shoppers, last 7 days"),
    h("p", { class: "hint" }, `${n(d.week.reduce((a, x) => a + x.shoppers, 0))} in total · days end at midnight ${d.timezone}`)), h("a", { class: "btn small", href: "#/analytics" }, "Analytics")),
  lineChart(d.week.map((x) => dateShort(x.date)), [{ values: d.week.map((x) => x.shoppers) }], { height: 170 }));

  const plan = h("section", { class: "panel stack" }, h("div", { class: "panel-head", style: { marginBottom: 0 } }, h("div", {}, h("h2", {}, "Plan usage"),
    h("p", { class: "hint" }, `${p.name ? `${p.name} plan · ` : ""}${p.period}. Resets on the 1st.`))),
  usageBar(p.sessions, p.sessions_limit, { unit: "shopper sessions", label: "Shopper sessions" }),
  usageBar(p.live_minutes, p.live_minutes_limit, { unit: "live-camera minutes", label: "Live camera" }),
  p.sessions_limit ? null : h("p", { class: "mute", style: { fontSize: "13.5px" } }, "Your plan has no session limit."));

  const latest = h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Latest shoppers"), h("p", { class: "hint" }, "Anonymous: no names, emails, addresses or pictures.")),
    h("a", { class: "btn small", href: "#/shoppers" }, "Open the inbox")),
  recent.items.length ? h("ul", { class: "feed" }, recent.items.slice(0, 6).map((s) => h("li", {},
    h("a", { href: `#/shoppers?s=${encodeURIComponent(s.id)}`, style: { textDecoration: "none", color: "inherit" } }, h("strong", {}, s.product || s.sku || "a product"),
      h("span", { class: "mute" }, ` · ${s.device || "device"} · ${s.modes.join(" + ") || "opened"}`),
      s.purchased ? h("span", {}, " ", chip("Bought", "good")) : s.added_to_cart ? h("span", {}, " ", chip("Added to cart", "good")) : null),
    h("time", {}, ago(s.started_at))))) : h("p", { class: "mute" }, "No shoppers yet. They appear here as soon as someone opens the try-on on your website."));

  const cats = (o.counts.by_category || []).length ? h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Products by category")),
    h("div", { class: "row wrap" }, o.counts.by_category.map((c) => h("a", { class: "catcard", href: `#/products?category=${c.category}` }, h("strong", {}, String(c.products)), h("span", {}, c.label))))) : null;
  const activity = h("section", { class: "panel" }, h("h2", { style: { marginBottom: "10px" } }, "Store activity"),
    o.activity.length ? h("ul", { class: "feed" }, o.activity.map((a) => h("li", {}, h("span", {}, a.text), h("time", {}, ago(a.at))))) : h("p", { class: "mute" }, "Nothing yet."));

  page.replaceChildren(...[
    head(`${greeting()}`, `${o.tenant.name}: today so far.`), verify, planBanner,
    h("div", { class: "kpis" },
      kpi("Shoppers today", n(t.shoppers), delta(t.shoppers, y.shoppers)),
      kpi("Try-ons today", n(t.tryons), { text: "photo or live camera" }),
      kpi("Added to cart after a try-on", n(t.add_to_cart), delta(t.add_to_cart, y.add_to_cart)),
      kpi("Orders after a try-on", n(t.orders), delta(t.orders, y.orders)),
      kpi("Live cameras now", n(t.live_now), { text: "shoppers using the camera" }, "accent")),
    setup,
    h("div", { class: "grid2" }, week, plan),
    h("div", { class: "grid2" }, latest, h("div", { class: "stack-l" }, website, activity)),
    cats,
  ].filter(Boolean));
}
