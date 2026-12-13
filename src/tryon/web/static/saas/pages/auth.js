// Sign in, sign up, password reset and email confirmation (loaded only on those screens).
import { api, session, h, toast, busy } from "../core.js";
import { loadGlb, drawModel } from "../preview.js";
import { CATS, field, go, hashParams, logo } from "../shell.js";

const root = document.getElementById("root");

// ═══ sign in / sign up / password reset / email confirmation ══════════════
// One model of each category, taken from the platform's demo library. 3.1: each product is drawn ONCE (the software
// renderer costs a long task per frame on a phone, and the old 25 fps turn kept the main thread busy while people typed
// their password); the next product follows every 5 s, only while the picture is on screen and the tab is visible.
const SHOWCASE = [["/demo-models/SUN-DEMO-01.glb", "Sunglasses"], ["/demo-models/CAP-DEMO-01.glb", "Caps & hats"],
  ["/demo-models/EAR-DEMO-02.glb", "Earrings"], ["/demo-models/DRS-DEMO-01.glb", "Dresses & clothing"]];
const SWAP_MS = 5000;
function showcase() {
  const canvas = h("canvas", { width: 640, height: 380, role: "img", "aria-label": "3D products of the four categories TryOn supports" });
  const label = h("span", { class: "showcase-label", "aria-live": "polite" }, SHOWCASE[0][1]);
  const dots = h("div", { class: "showcase-dots", "aria-hidden": "true" }, SHOWCASE.map((_, i) => h("i", { class: i ? "" : "on" })));
  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let idx = -1, visible = true, timer = 0;
  const idle = window.requestIdleCallback ? (f) => window.requestIdleCallback(f, { timeout: 1500 }) : (f) => setTimeout(f, 300);
  const show = (i) => loadGlb(SHOWCASE[i][0]).then((m) => {
    if (!canvas.isConnected) return;
    idle(() => {
      if (!canvas.isConnected) return;
      drawModel(canvas, m, -28, 10);
      idx = i; label.textContent = SHOWCASE[i][1];
      [...dots.children].forEach((d, k) => d.classList.toggle("on", k === i));
      schedule();
    });
  }).catch(() => {});
  const schedule = () => {
    clearTimeout(timer);
    if (reduce || !canvas.isConnected) return;
    timer = setTimeout(() => {
      if (!canvas.isConnected) return;
      if (visible && document.visibilityState === "visible") show((idx + 1) % SHOWCASE.length); else schedule();
    }, SWAP_MS);
  };
  if (window.IntersectionObserver) new IntersectionObserver(([e]) => { visible = e.isIntersecting; }).observe(canvas);
  setTimeout(() => show(0), 0);
  return h("div", { class: "showcase" }, canvas, h("div", { class: "showcase-foot" }, label, dots));
}

function authShell(form, title) {
  root.replaceChildren(h("div", { class: "auth" },
    h("section", { class: "auth-art" },
      h("a", { class: "wordmark", href: "/" }, logo(), "TryOn"),
      h("div", {}, h("h1", {}, "Let shoppers try your products on before they buy."),
        h("p", { style: { marginTop: "14px" } }, "Sunglasses, caps and hats, earrings and clothing, on the shopper's own camera. Add your products and 3D models, then one script. TryOn handles tracking, rendering and analytics."),
        h("ul", { class: "auth-cats" }, CATS.map(([, l]) => h("li", {}, l)))),
      showcase()),
    h("section", { class: "auth-form" }, form)));
  document.title = `${title} · TryOn`;
}

export function renderAuth(mode) {
  const err = h("div", { class: "msg bad", hidden: true });
  const ok = h("div", { class: "msg good", hidden: true });
  const show = (box, text) => { err.hidden = true; ok.hidden = true; box.textContent = text; box.hidden = false; };
  const f = (name, label, type = "text", extra = {}) => field(label, h("input", { type, name, required: true, autocomplete: extra.ac, minlength: extra.min, placeholder: extra.ph, maxlength: extra.max }), extra.help);
  const submit = (label) => h("button", { class: "btn primary", type: "submit" }, label);
  const token = hashParams().get("token") || "";

  if (mode === "verify") {
    const box = h("div", { class: "stack" }, h("h2", {}, "Confirming your email…"));
    authShell(box, "Confirm email");
    api("/auth/verify", { method: "POST", json: { token } })
      .then((r) => box.replaceChildren(h("h2", {}, "Email confirmed"), h("div", { class: "msg good" }, r.message), h("a", { class: "btn primary", href: session.token ? "#/home" : "#/login" }, session.token ? "Go to the dashboard" : "Sign in")))
      .catch((ex) => box.replaceChildren(h("h2", {}, "Link not valid"), h("div", { class: "msg bad" }, ex.message), h("a", { class: "btn", href: "#/home" }, "Go to the dashboard")));
    return;
  }

  if (mode === "forgot") {
    const form = h("form", { onsubmit: async (e) => {
      e.preventDefault();
      try { const r = await busy(form.querySelector("button[type=submit]"), () => api("/auth/forgot", { method: "POST", json: Object.fromEntries(new FormData(form)) }));
        show(ok, r.email_enabled === false ? `${r.message} If no email arrives, ask the platform administrator for a reset link.` : r.message); }
      catch (ex) { show(err, ex.message); }
    } }, h("h2", {}, "Reset your password"), h("p", { class: "mute" }, "Enter the email address of your account. We'll send you a link to choose a new password."),
    f("email", "Email", "email", { ac: "email" }), err, ok, submit("Send reset link"), h("p", { class: "mute" }, h("a", { href: "#/login" }, "Back to sign in")));
    return authShell(form, "Reset password");
  }

  if (mode === "reset") {
    const form = h("form", { onsubmit: async (e) => {
      e.preventDefault();
      const d = Object.fromEntries(new FormData(form));
      if (d.new_password !== d.confirm) return show(err, "The two passwords are not the same.");
      try { const r = await busy(form.querySelector("button[type=submit]"), () => api("/auth/reset", { method: "POST", json: { token, new_password: d.new_password } }));
        session.token = null; session.me = null; show(ok, r.message); form.querySelector("button[type=submit]").hidden = true; }
      catch (ex) { show(err, ex.message); }
    } }, h("h2", {}, "Choose a new password"),
    f("new_password", "New password", "password", { ac: "new-password", min: 10, help: "At least 10 characters. Signing in with the new password ends every other session." }),
    f("confirm", "Repeat the new password", "password", { ac: "new-password", min: 10 }), err, ok, submit("Save new password"), h("p", { class: "mute" }, h("a", { href: "#/login" }, "Sign in")));
    if (!token) show(err, "This page needs the link from the reset email.");
    return authShell(form, "New password");
  }

  const reg = mode === "register";
  const sells = h("fieldset", { class: "pick" }, h("legend", {}, "What do you sell?"),
    ...CATS.map(([k, l]) => h("label", {}, h("input", { type: "checkbox", name: "sells", value: k }), h("span", {}, l))));
  const terms = h("label", { class: "check" }, h("input", { type: "checkbox", name: "accept_terms", required: true }),
    h("span", {}, "I accept the ", h("a", { href: "/terms", target: "_blank", rel: "noopener" }, "terms"), " and the ", h("a", { href: "/privacy", target: "_blank", rel: "noopener" }, "privacy policy"), "."));
  const form = h("form", { onsubmit: async (e) => {
    e.preventDefault(); err.hidden = true;
    const fd = new FormData(form);
    const body = { email: fd.get("email"), password: fd.get("password") };
    if (reg) Object.assign(body, { company: fd.get("company"), name: fd.get("name") || "", sells: fd.getAll("sells"), accept_terms: fd.get("accept_terms") === "on" });
    try {
      const res = await busy(form.querySelector("button[type=submit]"), () => api(reg ? "/auth/register" : "/auth/login", { method: "POST", json: body }));
      session.token = res.token; session.me = { user: res.user, tenant: res.tenant };
      // came from /admin: a platform admin goes back there, everyone else to their workspace
      if (new URLSearchParams(location.search).get("next") === "admin" && res.user.is_platform_admin) location.href = "/admin";
      else go("home");
    } catch (ex) { show(err, ex.message); }
  } },
  h("h2", {}, reg ? "Create your retailer account" : "Welcome back"),
  h("p", { class: "mute" }, reg ? "Your own space for products, 3D models, widget settings and keys." : "Sign in to manage your virtual try-on."),
  reg ? f("company", "Store name", "text", { ph: "Your store name", max: 160 }) : null,
  reg ? field("Your name", h("input", { type: "text", name: "name", autocomplete: "name", maxlength: 160 })) : null,
  f("email", "Email", "email", { ac: "email", max: 255 }),
  f("password", "Password", "password", { ac: reg ? "new-password" : "current-password", min: reg ? 10 : undefined, help: reg ? "At least 10 characters." : null }),
  reg ? sells : null, reg ? terms : null,
  !reg ? h("p", { class: "mute", style: { marginTop: "-6px", fontSize: "14px" } }, h("a", { href: "#/forgot" }, "Forgot your password?")) : null,
  err,
  submit(reg ? "Create account" : "Sign in"),
  h("p", { class: "mute" }, reg ? "Already registered? " : "New to TryOn? ", h("a", { href: reg ? "#/login" : "#/register" }, reg ? "Sign in" : "Create an account")));
  authShell(form, reg ? "Create account" : "Sign in");
}

