// Shoppers: an inbox of anonymous try-on sessions, newest first, with filters and a detail panel. Server-side paging
// (cursor), served by the indexes of migration 0004. No names, emails, IP addresses or images exist to show.
import { api, h, ago, chip } from "../core.js";
import { hashParams, head } from "../shell.js";
import { dateTime, debounce, dur, n, skeleton, timeShort } from "../widgets.js";

const EVENT_LABEL = {
  widget_opened: "Opened the try-on", photo_analyzed: "Tried it on with a photo", analysis_failed: "Photo could not be used",
  live_started: "Started the live camera", live_stopped: "Stopped the live camera", mode_photo: "Switched to photo", mode_live: "Switched to live camera",
  product_switched: "Tried another product", snapshot_saved: "Saved a picture (on their device)", camera_error: "Camera problem", camera_denied: "Did not allow the camera",
  render_error: "Display problem", widget_closed: "Closed the try-on", recommendation_shown: "Was shown recommendations",
  recommendation_clicked: "Opened a recommendation", add_to_cart: "Added to cart", purchase: "Bought",
};
const PIN = { add_to_cart: "good", purchase: "good", camera_error: "bad", camera_denied: "bad", render_error: "bad", analysis_failed: "warn" };
const COLORS = ["#2f7a66", "#1c5b4a", "#8a5a00", "#5f6c64", "#123f34", "#a5652c"];
const CATS = { sunglasses: "Sunglasses", headwear: "Caps & hats", earrings: "Earrings", clothing: "Clothing" };

export default async function shoppers(page) {
  const want = hashParams().get("s");
  const f = { since: h("input", { type: "date", "aria-label": "From" }), until: h("input", { type: "date", "aria-label": "Until" }),
    category: h("select", { "aria-label": "Category" }, h("option", { value: "" }, "All categories")),
    device: h("select", { "aria-label": "Device" }, [["", "All devices"], ["mobile", "Phones"], ["tablet", "Tablets"], ["desktop", "Computers"]].map(([v, l]) => h("option", { value: v }, l))),
    mode: h("select", { "aria-label": "Mode" }, [["", "Photo or live"], ["photo", "Photo"], ["live", "Live camera"], ["none", "Opened only"]].map(([v, l]) => h("option", { value: v }, l))),
    outcome: h("select", { "aria-label": "Outcome" }, [["", "Any outcome"], ["cart", "Added to cart"], ["purchase", "Bought"], ["none", "No cart, no order"]].map(([v, l]) => h("option", { value: v }, l))),
    sku: h("input", { type: "search", placeholder: "Search by SKU", "aria-label": "Search by SKU" }) };
  const list = h("div", { class: "items", role: "listbox", "aria-label": "Shoppers" });
  const detail = h("div", { class: "inbox-detail" }, h("div", { class: "empty" }, h("h3", {}, "Pick a shopper"), h("p", {}, "Their try-on appears here: products tried, how long, device, and what happened.")));
  const more = h("button", { class: "btn small", type: "button", hidden: true, style: { margin: "12px auto" } }, "Load more");
  const count = h("span", { class: "mute", style: { fontSize: "13px" } });
  let cursor = null, loaded = 0, selected = null, loading = false;

  const params = () => {
    const p = new URLSearchParams();
    for (const [k, el] of Object.entries(f)) if (el.value.trim()) p.set(k, el.value.trim());
    return p;
  };
  async function load(reset) {
    if (loading) return; loading = true;
    if (reset) { cursor = null; loaded = 0; list.replaceChildren(skeleton("list")); }
    const p = params(); p.set("limit", "40"); if (cursor) p.set("cursor", cursor);
    try {
      const r = await api(`/dashboard/shoppers?${p}`);
      if (reset) {
        list.replaceChildren();
        if (f.category.options.length === 1) r.facets.categories.forEach((c) => f.category.append(h("option", { value: c }, CATS[c] || c)));
      }
      r.items.forEach((s) => list.append(item(s)));
      loaded += r.items.length;
      cursor = r.next_cursor; more.hidden = !cursor;
      count.textContent = loaded ? `${n(loaded)}${cursor ? "+" : ""} shopper${loaded === 1 ? "" : "s"}` : "";
      if (!loaded) list.replaceChildren(h("div", { class: "empty", style: { margin: "16px", border: 0 } }, h("p", {}, "No shoppers match these filters.")));
      if (reset && (want || r.items[0])) open(want || r.items[0].id, true);
    } catch (ex) { list.replaceChildren(h("div", { class: "msg bad", style: { margin: "12px" } }, ex.message)); }
    finally { loading = false; }
  }
  const reload = debounce(() => load(true), 300);
  Object.values(f).forEach((el) => el.addEventListener(el.tagName === "INPUT" && el.type === "search" ? "input" : "change", reload));
  more.addEventListener("click", () => load(false));

  function item(s) {
    const idx = parseInt(s.id.slice(0, 2), 16) % COLORS.length || 0;
    const el = h("button", { class: "inbox-item", type: "button", role: "option", "aria-selected": "false", "data-id": s.id, onclick: () => open(s.id) },
      h("span", { class: "av", style: { background: COLORS[idx] }, "aria-hidden": "true" }, s.id.slice(0, 2).toUpperCase()),
      h("span", { style: { minWidth: 0 } }, h("div", { class: "t" }, s.product || s.sku || "Opened the try-on"),
        h("div", { class: "s" }, [CATS[s.category] || s.category, s.device, s.modes.join(" + ") || "opened only"].filter(Boolean).join(" · "))),
      h("span", { class: "r" }, h("time", {}, ago(s.started_at)), s.purchased ? chip("Bought", "good") : s.added_to_cart ? chip("Cart", "good") : s.duration_seconds != null ? h("span", {}, dur(s.duration_seconds)) : null));
    return el;
  }

  async function open(id, quiet = false) {
    selected = id;
    list.querySelectorAll(".inbox-item").forEach((x) => x.setAttribute("aria-selected", String(x.dataset.id === id)));
    if (!quiet) history.replaceState(null, "", `#/shoppers?s=${encodeURIComponent(id)}`);
    detail.replaceChildren(skeleton("list"));
    try {
      const r = await api(`/dashboard/shoppers/${encodeURIComponent(id)}`);
      if (selected !== id) return;
      const s = r.session;
      detail.replaceChildren(
        h("div", { class: "stack", style: { gap: "6px" } }, h("div", { class: "row wrap" }, h("h2", {}, s.label),
          s.purchased ? chip("Bought", "good") : s.added_to_cart ? chip("Added to cart", "good") : chip("No cart yet", "")),
        h("p", { class: "mute" }, `${dateTime(s.started_at)} · ${s.duration_seconds != null ? `${dur(s.duration_seconds)} in the try-on` : "a short visit"}`)),
        h("dl", { class: "dl" },
          h("dt", {}, "Opened on"), h("dd", {}, `${s.product || s.sku || "—"} (${CATS[s.category] || s.category || "—"})`),
          h("dt", {}, "How"), h("dd", {}, s.modes.length ? s.modes.map((m) => (m === "live" ? `live camera${s.live_tracking ? ` (tracked ${s.live_tracking === "browser" ? "on the device" : "by TryOn"})` : ""}` : "photo")).join(", ") : "opened, did not try on"),
          h("dt", {}, "Device"), h("dd", {}, [s.device, s.os, s.browser].filter(Boolean).join(" · ") || "—"),
          h("dt", {}, "Events"), h("dd", {}, n(s.events))),
        h("div", { class: "stack", style: { gap: "8px" } }, h("h3", { style: { font: "600 14px var(--sans)" } }, `Products tried (${r.products_tried.length})`),
          h("ol", { class: "tried" }, r.products_tried.map((p, i) => h("li", {}, h("b", {}, String(i + 1)), p.name || p.sku)))),
        h("div", { class: "stack", style: { gap: "8px" } }, h("h3", { style: { font: "600 14px var(--sans)" } }, "What happened"),
          r.events.length ? h("ol", { class: "timeline" }, r.events.map((e) => h("li", {}, h("time", {}, timeShort(e.at)), h("span", { class: `pin ${PIN[e.type] || ""}` }),
            h("span", {}, EVENT_LABEL[e.type] || e.type, e.product && e.type !== "widget_opened" ? h("span", { class: "mute" }, ` · ${e.product}`) : null,
              e.meta && e.meta.value ? h("span", { class: "mute" }, ` · ${e.meta.value} ${e.meta.currency || ""}`) : null))))
            : h("p", { class: "mute" }, "No events recorded.")),
        h("p", { class: "mute", style: { fontSize: "12.5px" } }, "Anonymous by design: TryOn never stores who the shopper is, their address or their pictures."));
    } catch (ex) { detail.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  }

  page.replaceChildren(head("Shoppers", "Every try-on on your website, newest first. Pick one to see what they tried and what happened."),
    h("div", { class: "toolbar" }, f.sku, f.category, f.device, f.mode, f.outcome, h("label", { class: "row", style: { gap: "6px", fontSize: "13.5px" } }, "From", f.since),
      h("label", { class: "row", style: { gap: "6px", fontSize: "13.5px" } }, "to", f.until), h("span", { class: "grow" }), count),
    h("div", { class: "inbox" }, h("div", { class: "inbox-list" }, list, more), detail));
  await load(true);
}
