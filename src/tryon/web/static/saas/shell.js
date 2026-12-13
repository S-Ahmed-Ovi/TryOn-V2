// Small pieces shared by the merchant workspace pages (TryOn 3.1): page header, form field, icons, routing helpers.
import { h, session } from "./core.js";

export const ICONS = {
  overview: "M3 11l9-7 9 7v9a1 1 0 01-1 1h-5v-6H9v6H4a1 1 0 01-1-1z", products: "M4 7l8-4 8 4v10l-8 4-8-4zM4 7l8 4 8-4M12 11v10",
  assets: "M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10", widget: "M4 5h16v11H4zM8 21h8M12 16v5", integration: "M9 8l-5 4 5 4M15 8l5 4-5 4M13.500 5l-3 14",
  creator: "M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8zM18.5 14.5l.9 2.1 2.1.9-2.1.9-.9 2.1-.9-2.1-2.1-.9 2.1-.9zM5 15l.7 1.6 1.6.7-1.6.7L5 19.6l-.7-1.6-1.6-.7 1.6-.7z",
  billing: "M3 6h18v12H3zM3 10h18M7 15h4",
  analytics: "M4 20V10M10 20V4M16 20v-7M22 20H2", settings: "M12 8a4 4 0 100 8 4 4 0 000-8zM19 12l2-1-1-3-2 .5-1.500-1.500.5-2-3-1-1 2h-2l-1-2-3 1 .5 2L5 8.500 3 8 2 11l2 1v2l-2 1 1 3 2-.5L6.500 19l-.5 2 3 1 1-2h2l1 2 3-1-.5-2 1.500-1.500 2 .5 1-3-2-1z",
  admin: "M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6z",
  home: "M3 11l9-7 9 7v9a1 1 0 01-1 1h-5v-6H9v6H4a1 1 0 01-1-1z",
  shoppers: "M4 5h16v11H8l-4 4zM8 9h8M8 12h5",
  team: "M9 11a4 4 0 100-8 4 4 0 000 8zM2 21v-1a6 6 0 0112 0v1M17 11a3 3 0 100-6M22 21v-1a5 5 0 00-4-4.900",
  external: "M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 01-1 1H5a1 1 0 01-1-1V7a1 1 0 011-1h5",
};
export const icon = (name) => h("svg:svg", { viewBox: "0 0 24 24", width: 18, height: 18, fill: "none", stroke: "currentColor", "stroke-width": 1.7, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" }, h("svg:path", { d: ICONS[name] || ICONS.overview }));
// The TryOn mark: a fitting-room arch (the same mark as the website and the favicon).
export const logo = () => h("svg:svg", { viewBox: "0 0 32 32", width: 28, height: 28, "aria-hidden": "true" },
  h("svg:rect", { width: 32, height: 32, rx: 8, fill: "currentColor" }),
  h("svg:path", { d: "M10 25V14.5a6 6 0 0 1 12 0V25", fill: "none", stroke: "#e7c37a", "stroke-width": 2.6, "stroke-linecap": "round" }));

export const CATS = [["sunglasses", "Sunglasses & eyewear"], ["headwear", "Caps & hats"], ["earrings", "Earrings"], ["clothing", "Dresses & clothing"]];
export const go = (route) => { location.hash = `#/${route}`; };
export const hashParams = () => new URLSearchParams(location.hash.split("?")[1] || "");
let fieldSeq = 0;
// A labelled form row. 3.1: the label is tied to its control (for/id), and the help text is announced with it.
export const field = (label, input, help) => {
  const l = h("label", {}, label);
  const control = input && input.tagName && /^(INPUT|SELECT|TEXTAREA)$/.test(input.tagName) ? input : null;
  const p = help ? h("p", { class: "help" }, help) : null;
  if (control) {
    control.id ||= `f${++fieldSeq}`;
    l.htmlFor = control.id;
    if (p) { p.id = `${control.id}-help`; control.setAttribute("aria-describedby", p.id); }
  }
  return h("div", { class: "field" }, l, input, p);
};
export const isOwner = () => !!session.me && !session.me.view_as && (session.me.tenant.role === "owner" || session.me.user.is_platform_admin);
export const readOnly = () => !!(session.me && session.me.view_as);
export const fmtMoney = (v, cur) => { try { return new Intl.NumberFormat("en-US", { style: "currency", currency: cur || "BDT" }).format(+v); } catch { return `${v} ${cur}`; } };
export const head = (title, sub, ...actions) => h("div", { class: "page-head" }, h("div", {}, h("h1", {}, title), sub ? h("p", { class: "mute" }, sub) : null), h("div", { class: "row wrap" }, ...actions));
export const stat = (v, l) => h("div", { class: "stat" }, h("div", { class: "v" }, String(v)), h("div", { class: "l" }, l));
