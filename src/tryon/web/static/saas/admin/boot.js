// /admin gate: only platform administrators get past this file. Everyone else is sent to their workspace (/app) before
// any console code is downloaded; the console's API answers 403 to non-admins anyway.
import { api, session, h } from "../core.js";

const root = document.getElementById("root");
const gate = (title, text, href, label) => root.replaceChildren(h("div", { class: "gate" }, h("div", {}, h("h1", {}, title), h("p", { class: "mute" }, text),
  h("a", { class: "btn primary", href }, label))));

(async () => {
  if (!session.token) { location.replace("/app#/login"); return; }          // 3.2.1: one sign-in page for everyone
  let me;
  try { me = await api("/auth/me"); } catch { location.replace("/app#/login"); return; }
  if (me.view_as) { gate("You are viewing a store", "Leave the read-only store view first.", "/app#/home", "Back to the store view"); return; }
  if (!me.user.is_platform_admin) {
    gate("Platform administrators only", "This console is for the people who run TryOn. Taking you to your workspace…", "/app#/home", "Open my workspace");
    setTimeout(() => location.replace("/app#/home"), 1800);
    return;
  }
  session.me = me;
  const { start } = await import("./console.js");
  start();
})();
