// Shared helpers for the dashboard: API client, formatting, copy buttons. (3D previews: preview.js, loaded only by the
// pages that show models, so the first page load stays small.)
import { h, toast } from "../js/ui.js";

export { h, toast };

// ── session ────────────────────────────────────────────────────────────────
export const session = {
  get token() { try { return localStorage.getItem("tryon_token"); } catch { return null; } },
  set token(v) { try { v ? localStorage.setItem("tryon_token", v) : localStorage.removeItem("tryon_token"); } catch { /* storage blocked */ } },
  me: null,
};

export async function api(path, { method = "GET", json, form } = {}) {
  const headers = {};
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  let body;
  if (json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(json); }
  if (form) body = form;
  let res;
  try { res = await fetch(`/api/v1${path}`, { method, headers, body }); }
  catch { throw new Error("Cannot reach the TryOn server. Is it still running?"); }
  let data = null;
  try { data = await res.json(); } catch { /* empty */ }
  if (res.status === 401 && session.token && !path.startsWith("/auth/")) {
    let admin = null;
    try { admin = sessionStorage.getItem("tryon_admin_token"); sessionStorage.removeItem("tryon_admin_token"); } catch { /* blocked */ }
    session.token = admin; session.me = null;
    if (admin) { location.href = "/admin"; throw new Error("The read-only store view has ended."); }   // 3.1 view-as expired
    location.hash = "#/login";
    throw new Error("Your session has ended. Sign in again.");
  }
  if (!res.ok) {
    let msg = data && data.detail;
    if (Array.isArray(msg)) msg = msg.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
    throw Object.assign(new Error(msg || `Something went wrong (${res.status}).`), { status: res.status });
  }
  return data;
}

export const withToken = (url) => `${url}${url.includes("?") ? "&" : "?"}t=${encodeURIComponent(session.token || "")}`;

// ── formatting ─────────────────────────────────────────────────────────────
export const money = (v, cur = "USD") => (v == null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: cur }).format(v));
export function ago(iso) {
  if (!iso) return "never";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
export const bytes = (n) => (n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

export function copyBox(text, { multiline = false } = {}) {
  const btn = h("button", { type: "button", onclick: async () => {
    try { await navigator.clipboard.writeText(text); } catch {
      const ta = h("textarea", { style: { position: "fixed", opacity: "0" } }); ta.value = text; document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove();
    }
    btn.textContent = "Copied"; setTimeout(() => (btn.textContent = "Copy"), 1400);
  } }, "Copy");
  return h("div", { class: "copy" }, multiline ? h("pre", {}, text) : h("code", {}, text), btn);
}

export function chip(text, kind = "") { return h("span", { class: `chip ${kind}` }, h("i"), text); }

export async function busy(button, fn) {
  const label = [...button.childNodes];
  button.disabled = true;
  button.replaceChildren(h("span", { class: "spin" }), "Working…");
  try { return await fn(); }
  finally { button.disabled = false; button.replaceChildren(...label); }
}

