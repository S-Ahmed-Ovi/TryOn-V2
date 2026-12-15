// 3.2 image try-on on the product page: upload a product picture (with "Remove plain background" for photos taken on a
// plain background), mark where it sits (anchor point and real width, or the shoulder and hip lines for clothing) and
// see it on the reference head or body, drawn by the same renderer and adapters the widget uses.
import { api, h, toast, busy, withToken, chip, bytes } from "./core.js";
import { confirmDialog } from "./widgets.js";
import { removeBackground } from "../js/bgremove.js";
import { imageConfig, cardWidthCm } from "../js/image_model.js";
import { loadGlb } from "./preview.js";
import { render } from "../js/soft3d/engine.js";
import { createAdapter } from "../engine/engine.js";
import { compose } from "../engine/compose.js";
import { cameraFor } from "../engine/face.js";
import { referenceHead, facePose, referenceBody, drawMannequin } from "../engine/preview.js";

const field = (label, input, help) => h("div", { class: "field" }, h("label", {}, label), input, help ? h("p", { class: "help" }, help) : null);
const CHECKER = (ctx, w, hh, s = 12) => {
  for (let y = 0; y < hh; y += s) for (let x = 0; x < w; x += s) { ctx.fillStyle = ((x + y) / s) % 2 ? "#e9e6df" : "#f7f5f0"; ctx.fillRect(x, y, s, s); }
};
const MODES = [["auto", "Automatic: 3D model if there is one, otherwise the image"], ["model", "3D model only"], ["image", "Image only"]];
const HOW = {
  sunglasses: "A front view of the frames, lenses level, nothing else in the picture.",
  headwear: "A straight front view of the cap or hat.",
  earrings: "ONE earring, hanging straight. TryOn shows it on both ears (mirrored).",
  clothing: "The garment laid flat or on a hanger, front view, sleeves visible.",
};

/** The "Image try-on" panel of the product page. reload(): re-open the product page. */
export async function imageSection(p, reload) {
  const ov = p.overlay;
  const panel = h("section", { class: "panel stack", id: "image-tryon" });
  const mode = h("select", { "aria-label": "Which try-on to use", onchange: async (e) => {
    try { await api(`/dashboard/products/${p.id}`, { method: "PATCH", json: { tryon_mode: e.target.value } }); toast("Saved"); reload(); }
    catch (ex) { toast(ex.message); e.target.value = p.tryon_mode; }
  } }, MODES.map(([v, l]) => h("option", { value: v, ...(v === p.tryon_mode ? { selected: true } : {}) }, l)));
  const using = p.tryon_kind === "image" ? chip("Shoppers see the image", "good") : p.tryon_kind === "model" ? chip("Shoppers see the 3D model", "good") : chip("Nothing to show yet", "warn");
  panel.append(
    h("div", { class: "panel-head" }, h("div", {}, h("h2", {}, "Image try-on"),
      h("p", { class: "hint" }, "No 3D model? Upload a picture of the product with a transparent background and TryOn places it on the face or body. 3D looks best; an image is the quickest way to start.")), using),
    h("div", { class: "form-grid" }, field("Try-on uses", mode, "Both can be kept; this decides which one shoppers see.")),
    uploadForm(p, reload, !!ov));
  if (ov) panel.append(await editor(p, ov, reload));
  return panel;
}

// ── upload, with an optional plain-background cut-out made in the browser ──
function uploadForm(p, reload, replacing) {
  const file = h("input", { type: "file", accept: "image/png,image/webp,image/jpeg" });
  const cut = h("input", { type: "checkbox" });
  const tol = h("input", { type: "range", min: 2, max: 60, value: 16, "aria-label": "Tolerance" });
  const pv = h("canvas", { width: 360, height: 220, class: "upload-canvas", hidden: true, role: "img", "aria-label": "Picture to upload" });
  const note = h("div");
  let src = null;                // the chosen picture, decoded
  let result = null;             // what is uploaded: the original file or a cut-out PNG
  const redraw = () => {
    if (!src) return;
    const k = Math.min(1, 900 / Math.max(src.width, src.height));
    const w = Math.round(src.width * k), hh = Math.round(src.height * k);
    const work = Object.assign(document.createElement("canvas"), { width: w, height: hh });
    const wx = work.getContext("2d");
    wx.drawImage(src, 0, 0, w, hh);
    let msg = null;
    if (cut.checked) {
      const d = wx.getImageData(0, 0, w, hh);
      const r = removeBackground(d.data, w, hh, +tol.value);
      wx.putImageData(d, 0, 0);
      msg = r.removed < 0.03 ? h("div", { class: "msg warn" }, "Almost nothing was removed. Is the background plain and different from the product? Try a higher tolerance.")
        : r.removed > 0.97 ? h("div", { class: "msg warn" }, "Almost everything was removed. Lower the tolerance.")
          : h("div", { class: "msg good" }, `Background removed (${Math.round(r.removed * 100)} % of the picture). Check the edges below.`);
      result = work;
    } else result = null;
    const ctx = pv.getContext("2d");
    pv.height = Math.round(pv.width * hh / w);
    CHECKER(ctx, pv.width, pv.height);
    ctx.drawImage(work, 0, 0, pv.width, pv.height);
    pv.hidden = false;
    note.replaceChildren(...[msg].filter(Boolean));
  };
  file.addEventListener("change", async () => {
    const f = file.files[0];
    if (!f) return;
    try { src = await createImageBitmap(f); } catch { toast("This picture cannot be opened."); return; }
    cut.checked = f.type === "image/jpeg";                       // a JPEG has no transparency: offer the cut-out straight away
    redraw();
  });
  cut.addEventListener("change", redraw);
  tol.addEventListener("input", () => { if (cut.checked) redraw(); });
  const go = h("button", { class: "btn primary", type: "submit" }, replacing ? "Replace picture" : "Upload picture");
  const form = h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault();
    const f = file.files[0];
    if (!f) return toast("Choose a picture first.");
    const fd = new FormData();
    if (result) {
      const blob = await new Promise((res) => result.toBlob(res, "image/png"));
      fd.append("file", blob, f.name.replace(/\.\w+$/, "") + ".png");
    } else fd.append("file", f, f.name);
    try { await busy(go, () => api(`/dashboard/products/${p.id}/overlay`, { method: "POST", form: fd })); toast("Picture saved. Now check where it sits."); reload(); }
    catch (ex) { note.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  } },
  h("div", { class: "form-grid" },
    field(replacing ? "Replace the picture" : "Product picture", file, `PNG or WebP with a transparent background, or a photo on a plain background. ${HOW[p.category] || ""}`),
    field("Remove plain background", h("div", { class: "row wrap" }, h("label", { class: "switch" }, cut, h("span")), h("span", { class: "mute" }, "Tolerance"), tol),
      "For photos on white or one plain colour. Busy backgrounds need a PNG from a photo editor.")),
  pv, note, h("div", {}, go));
  return form;
}

// ── placement editor: marks on the picture + live preview on the reference head / body ──
async function editor(p, ov, reload) {
  const cat = p.category;
  let pl = structuredClone(ov.placement);
  const fileUrl = withToken(ov.file_url) + `&v=${ov.asset_id}-${ov.size_bytes}`;
  const pic = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error("The picture could not be loaded.")); i.src = fileUrl; });
  const msg = h("div");

  // left: the picture with its marks (click / drag to move them)
  const EW = 380, EH = Math.round(EW * Math.min(1.6, Math.max(0.35, pic.height / pic.width)));
  const k = Math.min(EW / pic.width, EH / pic.height);
  const iw = pic.width * k, ih = pic.height * k, ox = (EW - iw) / 2, oy = (EH - ih) / 2;
  const marks = h("canvas", { width: EW, height: EH, class: "upload-canvas mark-canvas", role: "img", "aria-label": "Product picture with its placement marks" });
  const mx = marks.getContext("2d");
  const toUV = (ev) => { const r = marks.getBoundingClientRect(); return [((ev.clientX - r.left) * EW / r.width - ox) / iw, ((ev.clientY - r.top) * EH / r.height - oy) / ih]; };
  const clamp = (x) => Math.round(Math.max(0, Math.min(1, x)) * 1e4) / 1e4;
  const drawMarks = () => {
    CHECKER(mx, EW, EH);
    mx.drawImage(pic, ox, oy, iw, ih);
    mx.lineWidth = 2;
    if (cat === "clothing") {
      mx.strokeStyle = "#1f8a5b"; mx.setLineDash([6, 5]);
      for (const v of [pl.top, pl.bottom]) { mx.beginPath(); mx.moveTo(ox, oy + v * ih); mx.lineTo(ox + iw, oy + v * ih); mx.stroke(); }
      mx.strokeStyle = "#c2410c";
      for (const u of [pl.left, pl.right]) { mx.beginPath(); mx.moveTo(ox + u * iw, oy); mx.lineTo(ox + u * iw, oy + ih); mx.stroke(); }
      mx.setLineDash([]);
    } else {
      const x = ox + pl.anchor[0] * iw, y = oy + pl.anchor[1] * ih;
      mx.strokeStyle = "#fff"; mx.lineWidth = 4; mx.beginPath(); mx.arc(x, y, 9, 0, Math.PI * 2); mx.stroke();
      mx.strokeStyle = "#c2410c"; mx.lineWidth = 2; mx.beginPath(); mx.arc(x, y, 9, 0, Math.PI * 2); mx.moveTo(x - 14, y); mx.lineTo(x + 14, y); mx.moveTo(x, y - 14); mx.lineTo(x, y + 14); mx.stroke();
    }
  };
  let drag = null;
  marks.addEventListener("pointerdown", (ev) => {
    const [u, v] = toUV(ev);
    if (cat === "clothing") {
      const d = { top: Math.abs(v - pl.top) * ih, bottom: Math.abs(v - pl.bottom) * ih, left: Math.abs(u - pl.left) * iw, right: Math.abs(u - pl.right) * iw };
      drag = Object.entries(d).sort((a, b) => a[1] - b[1])[0][0];
    } else drag = "anchor";
    marks.setPointerCapture(ev.pointerId);
    move(ev);
  });
  const move = (ev) => {
    if (!drag) return;
    const [u, v] = toUV(ev);
    if (drag === "anchor") pl.anchor = [clamp(u), clamp(v)];
    else if (drag === "top") pl.top = clamp(Math.min(v, pl.bottom - 0.05));
    else if (drag === "bottom") pl.bottom = clamp(Math.max(v, pl.top + 0.05));
    else if (drag === "left") pl.left = clamp(Math.min(u, pl.right - 0.05));
    else if (drag === "right") pl.right = clamp(Math.max(u, pl.left + 0.05));
    changed();
  };
  marks.addEventListener("pointermove", move);
  marks.addEventListener("pointerup", () => { drag = null; });
  marks.addEventListener("keydown", (ev) => {                    // keyboard: arrows move the anchor (face items)
    if (cat === "clothing" || !ev.key.startsWith("Arrow")) return;
    ev.preventDefault();
    const s = ev.shiftKey ? 0.02 : 0.005;
    const d = { ArrowLeft: [-s, 0], ArrowRight: [s, 0], ArrowUp: [0, -s], ArrowDown: [0, s] }[ev.key];
    pl.anchor = [clamp(pl.anchor[0] + d[0]), clamp(pl.anchor[1] + d[1])];
    changed();
  });
  marks.tabIndex = 0;

  // right: the preview, drawn like the widget draws it
  const W = 380, H = cat === "clothing" ? 500 : 420;
  const canvas = h("canvas", { width: W, height: H, class: "upload-canvas", role: "img", "aria-label": "Preview on the reference head or body" });
  const ctx = canvas.getContext("2d");
  const view = { yaw: cat === "earrings" ? 20 : 0 };
  const adapter = createAdapter(cat, { loadModel: (url) => loadGlb(url) });
  const head = cat === "clothing" ? null : referenceHead();
  const slot = cat === "earrings" ? "pair" : "main";
  const modelUrl = () => `${fileUrl}#tryon-image=${cardWidthCm(cat, pl)}`;
  const draw = () => {
    ctx.fillStyle = "#f3f1ec"; ctx.fillRect(0, 0, W, H);
    if (cat === "clothing") {
      const body = referenceBody(W, H, view.yaw);
      drawMannequin(ctx, body, W, H);
      compose(ctx, adapter.render({ body }, W, H, { ss: 1 }), { shadow: true });
    } else {
      const pose = facePose(view.yaw, 0, 52), m = pose.matrix;
      const img = render(head, { pose: { R: [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]], t: [m[3], m[7], m[11]], scale: 1 }, camera: cameraFor(W, H), unit: 1, ss: 1 });
      if (img) compose(ctx, { layers: [img] }, { shadow: false });
      compose(ctx, adapter.render({ pose }, W, H, { ss: 2 }));
    }
  };
  let loadedFor = "", pending = 0;
  const preview = async () => {
    try {
      const url = modelUrl();
      if (url !== loadedFor) { await adapter.load({ [slot]: url }, imageConfig(cat, pl, ov.width_px, ov.height_px)); loadedFor = url; }
      else adapter.setConfig(imageConfig(cat, pl, ov.width_px, ov.height_px));
      draw();
    } catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  };
  const changed = () => { drawMarks(); cancelAnimationFrame(pending); pending = requestAnimationFrame(preview); };

  // controls
  const controls = [];
  const num = (label, get, set, { min, max, step, unit = "" }) => {
    const r = h("input", { type: "range", min, max, step, value: get() });
    const n = h("input", { type: "number", min, max, step, value: get(), style: { width: "84px" } });
    const sync = (v) => { set(+v); r.value = v; n.value = v; changed(); };
    r.addEventListener("input", (e) => sync(e.target.value)); n.addEventListener("change", (e) => sync(e.target.value));
    return h("div", { class: "field" }, h("label", {}, `${label}${unit ? ` (${unit})` : ""}`), h("div", { class: "row" }, r, n));
  };
  if (cat === "clothing") {
    controls.push(field("Garment type", h("select", { onchange: (e) => { pl.region = e.target.value; changed(); } },
      [["upper", "Top (shoulders to hips)"], ["full", "Dress (shoulders down)"], ["lower", "Skirt or trousers (hips down)"]].map(([v, l]) => h("option", { value: v, ...(v === pl.region ? { selected: true } : {}) }, l)))));
    controls.push(h("p", { class: "hint" }, "Drag the orange lines onto the garment's ", h("b", {}, pl.region === "lower" ? "hip edges" : "shoulder seams"),
      " and the green lines onto the ", h("b", {}, pl.region === "lower" ? "waist and knee height" : "shoulder line and the hip line"), "."));
  } else {
    const [lo, hi] = ov.width_range_cm;
    controls.push(h("p", { class: "hint" }, "Click or drag on the picture to mark ", h("b", {}, ov.anchor_help), ". Arrow keys move the mark."));
    controls.push(num("Real width", () => pl.width_cm, (x) => { pl.width_cm = x; }, { min: lo, max: hi, step: cat === "earrings" ? 0.1 : 0.5, unit: "cm" }));
    controls.push(num("Rotate", () => pl.rotate_deg || 0, (x) => { pl.rotate_deg = x; }, { min: -45, max: 45, step: 0.5, unit: "°" }));
  }
  controls.push(h("label", { class: "mute" }, "Turn the preview ", h("input", { type: "range", min: -45, max: 45, value: view.yaw, oninput: (e) => { view.yaw = +e.target.value; draw(); } })));

  const save = h("button", { class: "btn primary", type: "button", onclick: () => busy(save, async () => {
    try { await api(`/dashboard/products/${p.id}/overlay/placement`, { method: "PUT", json: { placement: pl } }); msg.replaceChildren(h("div", { class: "msg good" }, "Saved. New try-on sessions use it straight away.")); }
    catch (ex) { msg.replaceChildren(h("div", { class: "msg bad" }, ex.message)); }
  }) }, "Save placement");
  const reset = h("button", { class: "btn", type: "button", onclick: () => { pl = structuredClone(ov.default_placement); reload(); } }, "Back to the default");
  reset.onclick = async () => {
    pl = structuredClone(ov.default_placement);
    try { await api(`/dashboard/products/${p.id}/overlay/placement`, { method: "PUT", json: { placement: pl } }); reload(); } catch (ex) { toast(ex.message); }
  };
  const del = h("button", { class: "btn danger", type: "button", onclick: async () => {
    if (!(await confirmDialog("Please confirm", "Remove this product's try-on picture?", { ok: "Remove" }))) return;
    try { await api(`/dashboard/products/${p.id}/overlay`, { method: "DELETE" }); reload(); } catch (ex) { toast(ex.message); }
  } }, "Remove picture");
  drawMarks();
  await preview();
  return h("div", { class: "stack" },
    h("div", { class: "row wrap" }, chip(`${ov.width_px} × ${ov.height_px} px`), chip(bytes(ov.size_bytes)), ov.source === "feed" ? chip("From your store feed") : null),
    h("div", { class: "place image-place" }, h("div", { class: "stack" }, h("div", { class: "mute", style: { fontSize: "13px" } }, "Your picture"), marks),
      h("div", { class: "stack" }, h("div", { class: "mute", style: { fontSize: "13px" } }, "Preview"), canvas)),
    h("div", { class: "place-controls" }, ...controls),
    h("div", { class: "msg warn" }, "Image try-on is flat: it follows the head or body, but a strongly turned head shows it from the side like a card. Use 3D models for the most realistic result."),
    msg, h("div", { class: "row wrap" }, save, reset, del));
}
