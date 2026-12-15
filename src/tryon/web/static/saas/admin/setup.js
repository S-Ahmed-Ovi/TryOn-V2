// Server setup (3.2): what works on this TryOn server, what is missing, and exactly which .env line turns it on.
import { api, h, chip, bytes } from "../core.js";
import { head } from "./console.js";

export default async function setup(page) {
  const d = await api("/admin/console/setup");
  const groups = {};
  for (const i of d.items) (groups[i.area] = groups[i.area] || []).push(i);
  const missing = d.items.filter((i) => !i.ok && !i.optional).length;
  page.replaceChildren(
    head("Server setup", "What this server can do, and what to add to .env (then restart TryOn) to switch more on. Secrets are never shown here."),
    h("div", { class: `banner ${missing ? "warn" : "good"}` }, missing ? `${missing} thing(s) to fix before going live.` : "Everything needed to run is in place. Optional extras are listed below."),
    h("div", { class: "kpis" },
      h("div", { class: "kpi" }, h("div", { class: "l" }, "Database size"), h("div", { class: "v" }, bytes(d.usage.database_bytes))),
      h("div", { class: "kpi" }, h("div", { class: "l" }, "Stored files"), h("div", { class: "v" }, bytes(d.usage.storage_bytes || 1)),
        h("div", { class: "mute" }, `${d.usage.storage_files.toLocaleString()} files${d.usage.storage_counted_partly ? " (counted in part)" : ""}`))),
    ...Object.entries(groups).map(([area, items]) => h("section", { class: "panel stack" }, h("h2", {}, area),
      h("ul", { class: "setup-list" }, items.map((i) => h("li", {},
        chip(i.ok ? "OK" : i.optional ? "Optional" : "To do", i.ok ? "good" : i.optional ? "" : "warn"),
        h("div", { class: "grow" }, h("div", {}, i.text), i.fix ? h("code", { class: "fix" }, i.fix) : null)))))));
}
