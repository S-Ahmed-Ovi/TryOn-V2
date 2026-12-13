// 3D model creator (under construction).
import { h, chip } from "../core.js";
import { head } from "../shell.js";

// ═══ 3D model creator (under construction) ════════════════════════════════
export default async function creator(page) {
  const step = (n, t, d) => h("li", {}, h("span", { class: "dot" }, String(n)), h("div", {}, h("strong", {}, t), h("p", { class: "mute" }, d)));
  page.replaceChildren(head("3D model creator", "Turn product photos into try-on-ready 3D models."),
    h("section", { class: "panel construction" },
      h("div", { class: "construction-badge" }, chip("Under construction", "warn")),
      h("h2", {}, "We are building this"),
      h("p", { class: "mute" }, "Soon you will be able to upload a few photos of a product and get a 3D model that is checked, sized and placed for try-on automatically. It isn't available yet."),
      h("ol", { class: "construction-steps" },
        step(1, "Upload photos", "Front, side and back pictures of the product on a plain background."),
        step(2, "TryOn builds the model", "A 3D model is generated, cleaned up and sized for its category."),
        step(3, "Check and publish", "Adjust the fit on the reference head or body, then offer it in your widget.")),
      h("div", { class: "drop disabled", "aria-disabled": "true" }, h("strong", {}, "Photo upload"), h("span", { class: "mute" }, "Available when the creator launches"))),
    h("section", { class: "panel stack" }, h("h2", {}, "Until then"),
      h("p", { class: "mute" }, "Upload a .glb or .gltf model you already have, or start with one of the platform's demo models (two sunglasses, a cap, a hat, earrings and garments)."),
      h("div", { class: "row wrap" }, h("a", { class: "btn primary", href: "#/assets" }, "Upload a 3D model"), h("a", { class: "btn", href: "#/assets" }, "Browse the demo models"))));
}

