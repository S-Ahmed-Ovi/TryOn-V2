/*! TryOn JavaScript SDK 2.x - virtual try-on for any website. https://YOUR-TRYON-HOST/docs/integration/PUBLIC_SDK_SPEC.md
 *
 *   <script src="https://YOUR-TRYON-HOST/sdk/v2/tryon.js" data-public-key="pk_..." defer></script>
 *   <button data-tryon-product-id="CAP-001">Try on</button>                       (no JavaScript needed)
 *   TryOn.open({ productId: "CAP-001" });                                        (or from your own code)
 *
 * The try-on runs in an isolated iframe served by TryOn. Your page never touches the camera, the tracking, the 3D models
 * or TryOn's internal APIs, and TryOn cannot read your page. Only your PUBLIC key is used here; never put a secret key
 * (sk_...) in a web page.
 *
 * API (stable within 2.x):  TryOn.version  TryOn.ready  TryOn.init(opts)  TryOn.open({productId})  TryOn.close()
 *   TryOn.switchProduct(id)  TryOn.isAvailable(id | ids)  TryOn.on(event, fn)  TryOn.off(event, fn)  TryOn.isOpen()
 *   TryOn.refresh()  TryOn.destroy()
 *   TryOn.track("add_to_cart" | "purchase", { productId, orderId?, value?, currency? })      (2.1: conversion analytics)
 * Events: ready, open, loaded, loading, productChange, tracking, snapshot, navigate, cameraError, error, close
 */
(function (window, document) {
  "use strict";
  var VERSION = "2.1.0";
  var PROTOCOL = 2;
  var ID_RE = /^[A-Za-z0-9._\-]{1,80}$/;
  var OPEN_TIMEOUT_MS = 25000;

  if (window.TryOn && typeof window.TryOn.version === "string") {
    if (window.TryOn.version.charAt(0) !== "2") console.warn("[TryOn] Another TryOn SDK (" + window.TryOn.version + ") is already on this page. Load only one.");
    return;
  }

  // ── errors ───────────────────────────────────────────────────────────────
  function TryOnError(code, message, extra) {
    var e = new Error(message || code);
    e.name = "TryOnError";
    e.code = code;
    if (extra) for (var k in extra) if (Object.prototype.hasOwnProperty.call(extra, k)) e[k] = extra[k];
    return e;
  }
  var HTTP_CODES = { 401: "invalid_key", 403: "origin_not_allowed", 429: "rate_limited" };

  // ── state ────────────────────────────────────────────────────────────────
  var script = document.currentScript || document.querySelector('script[src*="/sdk/v2/tryon.js"],script[src*="/widget.js"],script[src*="/tryon.js"][data-public-key]');
  var cfg = { publicKey: "", base: "", autoBind: true };
  var remote = null;                       // GET /config result
  var listeners = {};
  var current = null;                      // the open modal
  var availability = {};                   // productId -> resolve result
  var observer = null, refreshTimer = null;
  var readyResolve, readyReject, initialised = false;
  var ready = new Promise(function (res, rej) { readyResolve = res; readyReject = rej; });
  ready.catch(function () { /* reported through the error event */ });

  function emit(name, detail) {
    (listeners[name] || []).slice().forEach(function (fn) { try { fn(detail); } catch (e) { console.error("[TryOn] handler for '" + name + "' threw", e); } });
    try { window.dispatchEvent(new CustomEvent("tryon:" + name, { detail: detail })); } catch (e) { /* old browser */ }
  }

  // ── network (public key only) ────────────────────────────────────────────
  function request(method, path, body) {
    if (!cfg.publicKey) return Promise.reject(TryOnError("not_initialized", "TryOn is not set up: add data-public-key to the script tag or call TryOn.init()."));
    var opts = { method: method, mode: "cors", credentials: "omit", headers: { "X-TryOn-Key": cfg.publicKey } };
    if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    return fetch(cfg.base + path, opts).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (res.ok) return data;
        var d = data && data.detail, code = (d && d.code) || HTTP_CODES[res.status] || (res.status >= 500 ? "server_error" : "request_failed");
        var msg = (d && d.message) || (typeof d === "string" ? d : "TryOn is not available right now.");
        throw TryOnError(code, msg, { status: res.status });
      });
    }, function () { throw TryOnError("network_error", "Cannot reach TryOn at " + cfg.base + "."); });
  }

  // ── styles (inside a shadow root: your CSS cannot break the modal and ours cannot leak) ──
  var CSS = [
    ":host{all:initial}",
    ".ov{position:fixed;inset:0;z-index:2147483000;display:flex;align-items:center;justify-content:center;padding:16px;",
    "background:rgba(12,12,12,var(--op,.58));-webkit-backdrop-filter:blur(6px);backdrop-filter:blur(6px);opacity:0;transition:opacity .22s ease;",
    "font:500 15px/1.5 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;color:#1a1a1a}",
    ".ov[data-open]{opacity:1}",
    ".dlg{position:relative;width:min(1080px,100%);height:min(780px,100%);background:#fff;border-radius:18px;overflow:hidden;",
    "box-shadow:0 30px 80px rgba(0,0,0,.35);transform:translateY(14px) scale(.985);transition:transform .26s cubic-bezier(.2,.7,.2,1)}",
    ".dlg.medium{width:min(820px,100%);height:min(640px,100%)}",
    ".dlg.fullscreen{width:100%;height:100%;border-radius:0}",
    ".ov[data-open] .dlg{transform:none}",
    "iframe{position:absolute;inset:0;width:100%;height:100%;border:0;background:#fff;opacity:0;transition:opacity .2s}",
    ".dlg[data-ready] iframe{opacity:1}",
    ".st{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:32px;text-align:center;background:#fff}",
    ".dlg[data-ready] .st{display:none}",
    ".sp{width:30px;height:30px;border-radius:50%;border:3px solid #e6e3dd;border-top-color:var(--brand,#1a1a1a);animation:s .8s linear infinite}",
    "@keyframes s{to{transform:rotate(360deg)}}",
    "p{margin:0;max-width:36ch}.t{font-weight:600;font-size:17px}",
    "button{font:600 14px system-ui,sans-serif;padding:10px 18px;border-radius:999px;border:1px solid var(--brand,#1a1a1a);background:var(--brand,#1a1a1a);color:var(--on,#fff);cursor:pointer}",
    "button:focus-visible{outline:2px solid #1a1a1a;outline-offset:3px}",
    ".x{position:absolute;top:10px;right:10px;width:38px;height:38px;padding:0;border-radius:50%;background:#fff;color:#1a1a1a;border-color:#ddd;font-size:20px;line-height:1}",
    ".dlg[data-ready] .x{display:none}",
    "@media (max-width:640px){.ov.mfs{padding:0}.ov.mfs .dlg{width:100%;height:100%;border-radius:0}}",
    "@media (prefers-reduced-motion:reduce){.ov,.dlg,iframe{transition:none}.sp{animation-duration:2.4s}}"
  ].join("");
  var PAGE_CSS = "[data-tryon-state='unavailable']{opacity:.5;cursor:not-allowed}[data-tryon-state='unavailable'][data-tryon-hide-unavailable]{display:none!important}";

  function pageStyle() {
    if (document.getElementById("tryon-sdk2-style")) return;
    var s = document.createElement("style");
    s.id = "tryon-sdk2-style";
    s.textContent = PAGE_CSS;
    (document.head || document.documentElement).appendChild(s);
  }

  function luminance(hex) {
    var n = parseInt(String(hex || "#111111").slice(1), 16);
    var c = [n >> 16, (n >> 8) & 255, n & 255].map(function (v) { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }

  // ── buttons on the page ──────────────────────────────────────────────────
  function triggers() { return Array.prototype.slice.call(document.querySelectorAll("[data-tryon-product-id],[data-tryon-sku]")); }
  function idOf(el) { return el.getAttribute("data-tryon-product-id") || el.getAttribute("data-tryon-sku") || ""; }
  function setState(el, info) {
    var state = !info ? "error" : info.available ? "ready" : "unavailable";
    el.setAttribute("data-tryon-state", state);
    if (info && info.category) el.setAttribute("data-tryon-category", info.category);
    if (el.tagName === "BUTTON") el.disabled = state === "unavailable";
    el.setAttribute("aria-disabled", state === "unavailable" ? "true" : "false");
    if (state === "unavailable" && info && info.message && !el.title) el.title = info.message;
    if (el.getAttribute("data-tryon-label") === "auto" && remote && !el.textContent.trim()) el.textContent = remote.widget.button_text;
  }
  function refresh() {
    if (!cfg.autoBind || !cfg.publicKey) return Promise.resolve({});
    var els = triggers(), ids = [];
    els.forEach(function (el) { var id = idOf(el); if (ID_RE.test(id) && ids.indexOf(id) < 0 && !availability[id]) ids.push(id); });
    var job = ids.length ? isAvailable(ids) : Promise.resolve({});
    return job.then(function () {
      els.forEach(function (el) { var id = idOf(el); if (availability[id]) setState(el, availability[id]); });
      return availability;
    }, function (err) {
      els.forEach(function (el) { if (!availability[idOf(el)]) setState(el, null); });
      emit("error", { code: err.code, message: err.message });
      return availability;
    });
  }
  function scheduleRefresh() { clearTimeout(refreshTimer); refreshTimer = setTimeout(refresh, 150); }

  function onDocClick(e) {
    var el = e.target && e.target.closest && e.target.closest("[data-tryon-product-id],[data-tryon-sku]");
    if (!el || !cfg.autoBind) return;
    e.preventDefault();
    if (el.getAttribute("data-tryon-state") === "unavailable") return;
    open({ productId: idOf(el), opener: el }).catch(function () { /* shown in the modal and emitted as an event */ });
  }
  function onKey(e) { if (e.key === "Escape" && current) { e.stopPropagation(); close(); } }

  // ── the modal ────────────────────────────────────────────────────────────
  function statusBox(c) {
    var box = c.root.querySelector(".st");
    box.replaceChildren();
    return box;
  }
  function showLoading(c) {
    var box = statusBox(c);
    var sp = document.createElement("div"); sp.className = "sp";
    var p = document.createElement("p"); p.textContent = "Opening virtual try-on…";
    box.appendChild(sp); box.appendChild(p);
    box.setAttribute("role", "status");
  }
  function showError(c, err) {
    c.dialog.removeAttribute("data-ready");
    var box = statusBox(c);
    box.setAttribute("role", "alert");
    var t = document.createElement("p"); t.className = "t"; t.textContent = "Virtual try-on isn't available";
    var p = document.createElement("p"); p.textContent = err.message;
    var b = document.createElement("button"); b.type = "button"; b.textContent = "Close"; b.addEventListener("click", close);
    box.appendChild(t); box.appendChild(p); box.appendChild(b);
    try { b.focus(); } catch (e) { /* not focusable yet */ }
  }

  function open(options) {
    var opts = typeof options === "string" ? { productId: options } : (options || {});
    var productId = String(opts.productId || opts.sku || "");
    if (!ID_RE.test(productId)) {
      var bad = TryOnError("invalid_product_id", "productId must be 1-80 letters, digits, '.', '_' or '-'.");
      emit("error", { code: bad.code, message: bad.message, productId: productId });
      return Promise.reject(bad);
    }
    if (current) close();
    var w = (remote && remote.widget) || { modal: { size: "large", backdrop_close: true, backdrop_opacity: 0.58 }, mobile: { fullscreen: true }, primary_color: "#111111" };
    var host = document.createElement("div");
    host.setAttribute("data-tryon-modal", "");
    var root = host.attachShadow ? host.attachShadow({ mode: "closed" }) : host;
    var style = document.createElement("style"); style.textContent = CSS; root.appendChild(style);
    var overlay = document.createElement("div");
    overlay.className = "ov" + (w.mobile && w.mobile.fullscreen ? " mfs" : "");
    overlay.style.setProperty("--op", String(w.modal ? w.modal.backdrop_opacity : 0.58));
    overlay.style.setProperty("--brand", w.primary_color || "#111111");
    overlay.style.setProperty("--on", luminance(w.primary_color) > 0.45 ? "#111111" : "#ffffff");
    var dialog = document.createElement("div");
    dialog.className = "dlg " + ((w.modal && w.modal.size) || "large");
    dialog.setAttribute("role", "dialog"); dialog.setAttribute("aria-modal", "true"); dialog.setAttribute("aria-label", "Virtual try-on");
    var st = document.createElement("div"); st.className = "st"; dialog.appendChild(st);
    var x = document.createElement("button"); x.className = "x"; x.type = "button"; x.setAttribute("aria-label", "Close"); x.textContent = "×";
    x.addEventListener("click", close); dialog.appendChild(x);
    overlay.appendChild(dialog); root.appendChild(overlay);
    document.body.appendChild(host);
    var prevOverflow = document.documentElement.style.overflow;
    document.documentElement.style.overflow = "hidden";
    var c = current = { host: host, root: root, overlay: overlay, dialog: dialog, iframe: null, opener: opts.opener || document.activeElement,
      prevOverflow: prevOverflow, timer: null, productId: productId, session: null, settle: null, protocol: 1 };
    showLoading(c);
    requestAnimationFrame(function () { overlay.setAttribute("data-open", ""); });
    overlay.addEventListener("mousedown", function (e) { if (e.target === overlay && (!w.modal || w.modal.backdrop_close !== false)) close(); });
    emit("open", { productId: productId });
    emit("loading", { productId: productId, stage: "session" });

    return new Promise(function (resolve, reject) {
      c.settle = { resolve: resolve, reject: reject };
      ready.then(function () {
        return request("POST", "/api/v1/public/sessions", { product_id: productId, sdk_version: VERSION });
      }).then(function (session) {
        if (current !== c) return;
        c.session = session;
        remember(productId, session.session_id);
        var iframe = document.createElement("iframe");
        iframe.title = "Virtual try-on";
        iframe.setAttribute("allow", "camera; fullscreen");
        iframe.setAttribute("referrerpolicy", "no-referrer");
        iframe.src = cfg.base + "/widget?s=" + encodeURIComponent(session.token);
        c.iframe = iframe;
        dialog.appendChild(iframe);
        emit("loading", { productId: productId, stage: "widget" });
        c.timer = setTimeout(function () {
          if (current === c && !dialog.hasAttribute("data-ready")) fail(c, TryOnError("timeout", "The try-on took too long to start. Check your connection and try again."));
        }, OPEN_TIMEOUT_MS);
      }).catch(function (err) {
        if (current === c) fail(c, err.code ? err : TryOnError("server_error", String(err && err.message || err)));
      });
    });
  }

  function fail(c, err) {
    clearTimeout(c.timer);
    showError(c, err);
    emit("error", { code: err.code, message: err.message, productId: c.productId });
    if (c.settle) { c.settle.reject(err); c.settle = null; }
  }

  function close(immediate) {
    if (!current) return;
    var c = current; current = null;
    clearTimeout(c.timer);
    if (c.iframe && c.iframe.contentWindow) { try { c.iframe.contentWindow.postMessage({ ns: "tryon-sdk", v: PROTOCOL, type: "close" }, cfg.base); } catch (e) { /* gone */ } }
    c.overlay.removeAttribute("data-open");
    document.documentElement.style.overflow = c.prevOverflow;
    var remove = function () { if (c.host.parentNode) c.host.parentNode.removeChild(c.host); };
    if (immediate === true) remove(); else setTimeout(remove, 240);
    if (c.opener && c.opener.focus) { try { c.opener.focus(); } catch (e) { /* element is gone */ } }
    if (c.settle) { c.settle.reject(TryOnError("closed", "The try-on was closed before it finished loading.")); c.settle = null; }
    emit("close", { productId: c.productId, sessionId: c.session && c.session.session_id });
  }

  function switchProduct(productId) {
    if (!current || !current.iframe) return Promise.reject(TryOnError("not_open", "The try-on is not open."));
    if (!ID_RE.test(String(productId || ""))) return Promise.reject(TryOnError("invalid_product_id", "productId is not valid."));
    var c = current;
    return new Promise(function (resolve, reject) {
      var done = false;
      function onChange(d) { if (d.productId === productId && !done) { done = true; off("productChange", onChange); off("error", onErr); resolve(d); } }
      function onErr(d) { if (d.code === "product_unavailable" && !done) { done = true; off("productChange", onChange); off("error", onErr); reject(TryOnError(d.code, d.message)); } }
      on("productChange", onChange); on("error", onErr);
      c.iframe.contentWindow.postMessage({ ns: "tryon-sdk", v: PROTOCOL, type: "switch_product", productId: productId }, cfg.base);
      setTimeout(function () { if (!done) { done = true; off("productChange", onChange); off("error", onErr); reject(TryOnError("timeout", "The try-on did not switch products.")); } }, 8000);
    });
  }

  // ── messages from the widget (origin, source and shape are all checked) ──
  function onMessage(ev) {
    var c = current;
    if (!c || !c.iframe || ev.origin !== cfg.base || ev.source !== c.iframe.contentWindow) return;
    var d = ev.data;
    if (!d || typeof d !== "object" || d.ns !== "tryon-widget" || (d.v !== 1 && d.v !== 2) || typeof d.type !== "string") return;
    switch (d.type) {
      case "ready":
        clearTimeout(c.timer);
        c.dialog.setAttribute("data-ready", "");
        try { c.iframe.focus(); } catch (e) { /* ignore */ }
        c.iframe.contentWindow.postMessage({ ns: "tryon-sdk", v: PROTOCOL, type: "init", host: location.origin, sdkVersion: VERSION }, cfg.base);
        var info = { productId: c.productId, sessionId: c.session && c.session.session_id, category: d.category || (c.session && c.session.product.category) };
        emit("loaded", info);
        if (c.settle) { c.settle.resolve(info); c.settle = null; }
        break;
      case "close": close(); break;
      case "error":
        if (typeof d.message === "string") {
          var err = { code: typeof d.code === "string" ? d.code : "widget_error", message: d.message.slice(0, 300), productId: c.productId };
          if (!c.dialog.hasAttribute("data-ready")) fail(c, TryOnError(err.code, err.message)); else emit("error", err);
        }
        break;
      case "product_changed":
        if (typeof d.productId === "string" && ID_RE.test(d.productId)) { c.productId = d.productId; emit("productChange", { productId: d.productId, category: d.category }); }
        break;
      case "camera_error":
        emit("cameraError", { code: typeof d.code === "string" ? d.code : "camera_unavailable", message: String(d.message || "").slice(0, 300) });
        break;
      case "loading": emit("loading", { productId: c.productId, stage: String(d.stage || "") }); break;
      case "tracking": emit("tracking", { state: String(d.state || "") }); break;
      case "snapshot": emit("snapshot", { productId: c.productId }); break;
      case "navigate":
        if (typeof d.sku === "string" || typeof d.productId === "string") emit("navigate", { productId: d.productId || d.sku });
        break;
      default: break;                                    // unknown types are ignored (forward compatible)
    }
  }

  // ── conversion tracking (2.1) ─────────────────────────────────────────────
  // The try-on sessions of the last 7 days are remembered on this site (localStorage, no personal data) so a later
  // add-to-cart or purchase of the same product can be attributed to the try-on in the merchant's analytics.
  var TRIED_KEY = "tryon.tried", TRIED_DAYS = 7;
  function tried() {
    try {
      var all = JSON.parse(window.localStorage.getItem(TRIED_KEY) || "{}"), now = Date.now(), out = {};
      Object.keys(all).forEach(function (id) { if (all[id] && now - all[id].t < TRIED_DAYS * 864e5) out[id] = all[id]; });
      return out;
    } catch (e) { return {}; }
  }
  function remember(productId, sessionId) {
    try {
      var all = tried();
      all[productId] = { s: sessionId, t: Date.now() };
      var ids = Object.keys(all).sort(function (a, b) { return all[b].t - all[a].t; }).slice(0, 50), keep = {};
      ids.forEach(function (id) { keep[id] = all[id]; });
      window.localStorage.setItem(TRIED_KEY, JSON.stringify(keep));
    } catch (e) { /* storage blocked: attribution is simply skipped */ }
  }
  function track(type, data) {
    var d = data || {};
    if (type !== "add_to_cart" && type !== "purchase") return Promise.reject(TryOnError("invalid_event", "TryOn.track() accepts \"add_to_cart\" or \"purchase\"."));
    var ids = [].concat(d.productIds || (d.productId != null ? [d.productId] : [])).map(String).filter(function (id) { return ID_RE.test(id); }).slice(0, 50);
    if (!ids.length) return Promise.reject(TryOnError("invalid_product_id", "Give the productId (or productIds) of what was added or bought."));
    var t = tried();
    return ready.then(function () {
      return request("POST", "/api/v1/public/events", {
        type: type, product_ids: ids, sessions: ids.map(function (id) { return t[id] ? t[id].s : ""; }),
        order_id: d.orderId != null ? String(d.orderId).slice(0, 80) : "", value: typeof d.value === "number" ? d.value : null,
        currency: d.currency ? String(d.currency).slice(0, 8) : "",
      });
    });
  }

  // ── public API ───────────────────────────────────────────────────────────
  function on(name, fn) { if (typeof fn === "function") (listeners[name] = listeners[name] || []).push(fn); return api; }
  function off(name, fn) { listeners[name] = (listeners[name] || []).filter(function (f) { return f !== fn; }); return api; }

  function isAvailable(ids) {
    var list = Array.isArray(ids) ? ids : [ids];
    var clean = list.map(String).filter(function (id) { return ID_RE.test(id); });
    if (!clean.length) return Promise.reject(TryOnError("invalid_product_id", "Give one or more valid product ids."));
    return ready.then(function () {
      return request("POST", "/api/v1/public/products/resolve", { product_ids: clean.slice(0, 200) });
    }).then(function (data) {
      var out = {};
      clean.forEach(function (id) {
        var r = data.products && data.products[id];
        availability[id] = r || { available: false, reason: "not_found" };
        out[id] = availability[id];
      });
      return Array.isArray(ids) ? out : out[clean[0]];
    });
  }

  function init(options) {
    if (initialised) return ready;
    var o = options || {};
    cfg.publicKey = String(o.publicKey || "");
    cfg.base = String(o.baseUrl || "").replace(/\/+$/, "") || (script && script.src ? new URL(script.src, location.href).origin : "");
    cfg.autoBind = o.autoBind !== false;
    if (!/^pk_/.test(cfg.publicKey)) {
      var e = TryOnError("invalid_key", "TryOn needs your PUBLIC key (pk_...). Never put a secret key (sk_...) in a web page.");
      console.error("[TryOn] " + e.message);
      readyReject(e);
      emit("error", { code: e.code, message: e.message });
      return ready;
    }
    initialised = true;
    pageStyle();
    window.addEventListener("message", onMessage);
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("click", onDocClick);
    request("GET", "/api/v1/public/config").then(function (data) {
      remote = data;
      readyResolve({ version: VERSION, categories: data.categories });
      emit("ready", { version: VERSION });
      if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", refresh); else refresh();
      if (cfg.autoBind && "MutationObserver" in window) {
        observer = new MutationObserver(scheduleRefresh);
        observer.observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-tryon-product-id", "data-tryon-sku"] });
      }
    }, function (err) {
      console.error("[TryOn] " + err.message);
      readyReject(err);
      emit("error", { code: err.code, message: err.message });
      triggers().forEach(function (el) { setState(el, null); });
    });
    return ready;
  }

  function destroy() {
    close(true);
    if (observer) observer.disconnect();
    clearTimeout(refreshTimer);
    window.removeEventListener("message", onMessage);
    document.removeEventListener("keydown", onKey, true);
    document.removeEventListener("click", onDocClick);
    var s = document.getElementById("tryon-sdk2-style"); if (s && s.parentNode) s.parentNode.removeChild(s);
    listeners = {}; availability = {};
    if (window.TryOn === api) delete window.TryOn;
  }

  var api = {
    version: VERSION, protocol: PROTOCOL, ready: ready,
    init: init, open: open, close: function () { close(); }, switchProduct: switchProduct, isAvailable: isAvailable,
    on: on, off: off, refresh: function () { availability = {}; return refresh(); }, destroy: destroy,
    isOpen: function () { return !!current; }, track: track,
  };
  window.TryOn = api;

  var key = script && (script.getAttribute("data-public-key") || script.getAttribute("data-key"));
  if (key) init({ publicKey: key, autoBind: script.getAttribute("data-auto-bind") !== "false", baseUrl: script.getAttribute("data-base-url") || "" });
})(window, document);
