/*! TryOn SDK loader v1.0 - add virtual try-on to any website.
 *
 *   <script src="https://YOUR-TRYON-HOST/sdk/loader.js" data-key="pk_test_..." async></script>
 *   <button data-tryon-sku="YOUR-SKU">Try on virtually</button>
 *
 * What it does: finds every [data-tryon-sku] element, asks TryOn which of those products have a 3D model, and on click
 * opens TryOn's hosted widget in an iframe (the widget is NOT part of your page, so your page and TryOn cannot read each
 * other's data). It only ever uses your PUBLIC key; there are no secrets in this file or on your page.
 * JavaScript API:  TryOn.open(sku)  TryOn.close()  TryOn.refresh()   Events on window: tryon:opened, tryon:closed, tryon:navigate
 */
(function () {
  "use strict";
  if (window.TryOn && window.TryOn.version) return;

  var script = document.currentScript || document.querySelector('script[data-key][src*="/sdk/loader.js"]');
  var key = script && script.getAttribute("data-key");
  var base = script && script.src ? new URL(script.src, location.href).origin : "";
  var VERSION = "1.0.0";
  var SKU_RE = /^[A-Za-z0-9._\-]{1,80}$/;

  if (!key || !base) {
    console.error("[TryOn] The loader script needs a data-key attribute with your public key (pk_...).");
    return;
  }

  // ── styles ───────────────────────────────────────────────────────────────
  var css = [
    ".tryon-sdk-overlay{position:fixed;inset:0;z-index:2147483000;display:flex;align-items:center;justify-content:center;padding:16px;",
    "background:rgba(12,12,12,.58);-webkit-backdrop-filter:blur(6px);backdrop-filter:blur(6px);opacity:0;transition:opacity .22s ease}",
    ".tryon-sdk-overlay[data-open]{opacity:1}",
    ".tryon-sdk-dialog{position:relative;width:min(1080px,100%);height:min(780px,100%);background:#fff;border-radius:18px;overflow:hidden;",
    "box-shadow:0 30px 80px rgba(0,0,0,.35);transform:translateY(14px) scale(.985);transition:transform .26s cubic-bezier(.2,.7,.2,1)}",
    ".tryon-sdk-overlay[data-open] .tryon-sdk-dialog{transform:none}",
    ".tryon-sdk-dialog iframe{position:absolute;inset:0;width:100%;height:100%;border:0;background:#fff;opacity:0;transition:opacity .2s}",
    ".tryon-sdk-dialog[data-ready] iframe{opacity:1}",
    ".tryon-sdk-status{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:32px;",
    "text-align:center;font:500 15px/1.5 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;color:#1a1a1a;background:#fff}",
    ".tryon-sdk-dialog[data-ready] .tryon-sdk-status{display:none}",
    ".tryon-sdk-spinner{width:30px;height:30px;border-radius:50%;border:3px solid #e6e3dd;border-top-color:#1a1a1a;animation:tryon-sdk-spin .8s linear infinite}",
    "@keyframes tryon-sdk-spin{to{transform:rotate(360deg)}}",
    ".tryon-sdk-status p{margin:0;max-width:34ch}.tryon-sdk-status .tryon-sdk-title{font-weight:600;font-size:17px}",
    ".tryon-sdk-status button{font:600 14px system-ui,sans-serif;padding:10px 18px;border-radius:999px;border:1px solid #1a1a1a;background:#1a1a1a;color:#fff;cursor:pointer}",
    ".tryon-sdk-status button:focus-visible{outline:2px solid #1a1a1a;outline-offset:3px}",
    "[data-tryon-state='unavailable']{opacity:.5;cursor:not-allowed}",
    "@media (max-width:640px){.tryon-sdk-overlay{padding:0}.tryon-sdk-dialog{width:100%;height:100%;border-radius:0}}",
    "@media (prefers-reduced-motion:reduce){.tryon-sdk-overlay,.tryon-sdk-dialog,.tryon-sdk-dialog iframe{transition:none}.tryon-sdk-spinner{animation-duration:2.4s}}"
  ].join("");
  var style = document.createElement("style");
  style.id = "tryon-sdk-style";
  style.textContent = css;
  document.head.appendChild(style);

  // ── network ──────────────────────────────────────────────────────────────
  function post(path, body) {
    return fetch(base + path, {
      method: "POST", mode: "cors", credentials: "omit",
      headers: { "Content-Type": "application/json", "X-TryOn-Key": key },
      body: JSON.stringify(body)
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok) { var err = new Error(typeof data.detail === "string" ? data.detail : "TryOn is not available right now."); err.status = res.status; throw err; }
        return data;
      });
    }, function () { throw new Error("Cannot reach TryOn at " + base + ". Check that the TryOn server is running."); });
  }

  // ── buttons: mark which products can be tried on ─────────────────────────
  var checked = {};
  function triggers() { return Array.prototype.slice.call(document.querySelectorAll("[data-tryon-sku]")); }
  function setState(el, state, title) {
    el.setAttribute("data-tryon-state", state);
    if (el.tagName === "BUTTON") el.disabled = state === "unavailable";
    el.setAttribute("aria-disabled", state === "unavailable" ? "true" : "false");
    if (title) el.title = title;
  }
  function refresh() {
    var els = triggers().filter(function (el) { return !checked[el.getAttribute("data-tryon-sku")] || !el.hasAttribute("data-tryon-state"); });
    var skus = [];
    els.forEach(function (el) { var s = el.getAttribute("data-tryon-sku"); if (SKU_RE.test(s) && skus.indexOf(s) < 0) skus.push(s); });
    if (!skus.length) return Promise.resolve();
    return post("/api/v1/public/availability", { skus: skus }).then(function (data) {
      els.forEach(function (el) {
        var sku = el.getAttribute("data-tryon-sku"), info = data.products && data.products[sku];
        checked[sku] = true;
        if (info && info.available) setState(el, "ready");
        else setState(el, "unavailable", "3D try-on is not available for this product yet");
      });
    }).catch(function (err) {
      console.warn("[TryOn] " + err.message);
      els.forEach(function (el) { setState(el, "error"); });
    });
  }

  // ── the modal ────────────────────────────────────────────────────────────
  var current = null;           // { overlay, dialog, iframe, opener, timer }

  function statusBox(dialog, html) {
    var box = dialog.querySelector(".tryon-sdk-status");
    if (!box) { box = document.createElement("div"); box.className = "tryon-sdk-status"; box.setAttribute("role", "status"); dialog.appendChild(box); }
    box.replaceChildren();
    return box;
  }
  function showLoading(dialog) {
    var box = statusBox(dialog);
    var sp = document.createElement("div"); sp.className = "tryon-sdk-spinner";
    var p = document.createElement("p"); p.textContent = "Opening virtual try-on…";
    box.appendChild(sp); box.appendChild(p);
  }
  function showError(message) {
    if (!current) return;
    var box = statusBox(current.dialog);
    box.setAttribute("role", "alert");
    var t = document.createElement("p"); t.className = "tryon-sdk-title"; t.textContent = "Virtual try-on isn't available";
    var p = document.createElement("p"); p.textContent = message;
    var b = document.createElement("button"); b.type = "button"; b.textContent = "Close"; b.addEventListener("click", close);
    box.appendChild(t); box.appendChild(p); box.appendChild(b);
    b.focus();
  }

  function open(sku, opener) {
    if (!SKU_RE.test(String(sku || ""))) { console.error("[TryOn] Invalid product SKU."); return; }
    if (current) close();
    var overlay = document.createElement("div");
    overlay.className = "tryon-sdk-overlay";
    var dialog = document.createElement("div");
    dialog.className = "tryon-sdk-dialog";
    dialog.setAttribute("role", "dialog"); dialog.setAttribute("aria-modal", "true"); dialog.setAttribute("aria-label", "Virtual try-on");
    overlay.appendChild(dialog);
    showLoading(dialog);
    document.body.appendChild(overlay);
    var prevOverflow = document.documentElement.style.overflow;
    document.documentElement.style.overflow = "hidden";
    requestAnimationFrame(function () { overlay.setAttribute("data-open", ""); });
    current = { overlay: overlay, dialog: dialog, iframe: null, opener: opener || document.activeElement, prevOverflow: prevOverflow, timer: null };
    overlay.addEventListener("mousedown", function (e) { if (e.target === overlay) close(); });

    var mine = current;
    post("/api/v1/public/widget/session", { sku: sku }).then(function (session) {
      if (current !== mine) return;
      var iframe = document.createElement("iframe");
      iframe.title = "Virtual try-on";
      iframe.setAttribute("allow", "camera; fullscreen");
      iframe.setAttribute("referrerpolicy", "no-referrer");
      iframe.src = base + "/widget?s=" + encodeURIComponent(session.token);
      mine.iframe = iframe;
      dialog.appendChild(iframe);
      mine.timer = setTimeout(function () { if (current === mine && !dialog.hasAttribute("data-ready")) showError("The try-on took too long to start. Check your connection and try again."); }, 25000);
      window.dispatchEvent(new CustomEvent("tryon:opened", { detail: { sku: sku } }));
    }).catch(function (err) { if (current === mine) showError(err.message); });
  }

  function close() {
    if (!current) return;
    var c = current; current = null;
    clearTimeout(c.timer);
    c.overlay.removeAttribute("data-open");
    document.documentElement.style.overflow = c.prevOverflow;
    setTimeout(function () { c.overlay.remove(); }, 240);
    if (c.opener && c.opener.focus) try { c.opener.focus(); } catch (e) { /* element is gone */ }
    window.dispatchEvent(new CustomEvent("tryon:closed"));
  }

  // ── messages from the widget (validate origin, source and shape) ─────────
  window.addEventListener("message", function (ev) {
    if (!current || !current.iframe) return;
    if (ev.origin !== base || ev.source !== current.iframe.contentWindow) return;
    var d = ev.data;
    if (!d || typeof d !== "object" || d.ns !== "tryon-widget" || d.v !== 1 || typeof d.type !== "string") return;
    if (d.type === "ready") {
      clearTimeout(current.timer);
      current.dialog.setAttribute("data-ready", "");
      current.iframe.focus();
      current.iframe.contentWindow.postMessage({ ns: "tryon-sdk", v: 1, type: "init", host: location.origin }, base);
    } else if (d.type === "close") {
      close();
    } else if (d.type === "error" && typeof d.message === "string") {
      showError(d.message.slice(0, 300));
    } else if (d.type === "navigate" && typeof d.sku === "string" && SKU_RE.test(d.sku)) {
      var evt = new CustomEvent("tryon:navigate", { detail: { sku: d.sku }, cancelable: true });
      window.dispatchEvent(evt);
    }
  });

  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && current) { e.stopPropagation(); close(); } }, true);
  document.addEventListener("click", function (e) {
    var el = e.target.closest && e.target.closest("[data-tryon-sku]");
    if (!el) return;
    e.preventDefault();
    if (el.getAttribute("data-tryon-state") === "unavailable") return;
    open(el.getAttribute("data-tryon-sku"), el);
  });

  // ── start ────────────────────────────────────────────────────────────────
  var timer = null;
  function schedule() { clearTimeout(timer); timer = setTimeout(refresh, 120); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", refresh); else refresh();
  if ("MutationObserver" in window) new MutationObserver(schedule).observe(document.documentElement, { childList: true, subtree: true });

  window.TryOn = { version: VERSION, open: function (sku) { open(sku); }, close: close, refresh: function () { checked = {}; return refresh(); } };
})();
