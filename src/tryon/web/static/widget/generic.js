// Photo try-on for the categories that use the rendering adapters (headwear, earrings, clothing - and sunglasses when a
// merchant's own placement is configured). The sunglasses photo flow with face-shape ranking stays in stage.js.
import { createAdapter } from "../engine/engine.js";
import { compose } from "../engine/compose.js";
import { loadModel } from "../js/models.js";

const OUT_W = 900;                       // photos are drawn at most this wide

export const TEXTS = {
  sunglasses: { title: "See them on your face", sub: "Upload a clear, front-facing photo, or use your camera.", analyzing: ["Finding your face…", "Measuring…", "Fitting the frames…"] },
  headwear: { title: "See it on your head", sub: "Upload a front-facing photo with your forehead visible, or use your camera.", analyzing: ["Finding your face…", "Working out your head position…", "Fitting the hat…"] },
  earrings: { title: "See them on you", sub: "Upload a front-facing photo with your ears visible, or use your camera.", analyzing: ["Finding your face…", "Estimating where your ears are…", "Hanging the earrings…"] },
  clothing: { title: "See it on you", sub: "Upload a photo showing you from the shoulders to below the hips, facing the camera, or use your camera.", analyzing: ["Finding your body…", "Measuring shoulders and hips…", "Fitting the garment…"] },
};

export class GenericTryOn {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.adapter = null;
    this.category = null;
    this.photo = null;
    this.tracking = null;
    this.adjust = { size: 1, lift: 0, shift: 0 };
    this.lastStatus = null;
  }

  /** Load the adapter + models of a widget product (bootstrap product entry). */
  async setProduct(p) {
    if (!this.adapter || this.category !== p.adapter) {
      if (this.adapter) this.adapter.dispose();
      this.adapter = createAdapter(p.adapter, { loadModel });
      this.category = p.adapter;
    }
    await this.adapter.load(p.models, p.tracking);
    this.adapter.setAdjust(this.adjust);
    if (this.photo) this.draw();
  }

  setPhoto(canvas, tracking) {
    const k = Math.min(1, OUT_W / canvas.width);
    const w = Math.round(canvas.width * k), h = Math.round(canvas.height * k);
    this.photo = Object.assign(document.createElement("canvas"), { width: w, height: h });
    this.photo.getContext("2d").drawImage(canvas, 0, 0, w, h);
    this.tracking = tracking;
    this.adapter && this.adapter.reset();
    this.draw();
  }

  setAdjust(adjust) {
    this.adjust = { ...this.adjust, ...adjust };
    if (this.adapter) this.adapter.setAdjust(this.adjust);
    if (this.photo) this.draw();
  }

  draw() {
    const p = this.photo;
    if (!p) return null;
    const c = this.canvas;
    if (c.width !== p.width || c.height !== p.height) { c.width = p.width; c.height = p.height; }
    this.ctx.drawImage(p, 0, 0);
    if (!this.adapter || !this.adapter.ready) return null;
    const out = this.adapter.render(this.tracking, p.width, p.height, { mirrored: false, ss: 2 });
    compose(this.ctx, out);
    this.lastStatus = out;
    return out;
  }

  toBlob(siteName = "") {
    const out = document.createElement("canvas");
    out.width = this.canvas.width; out.height = this.canvas.height;
    const x = out.getContext("2d");
    x.drawImage(this.canvas, 0, 0);
    if (siteName) {
      x.font = `${Math.round(out.width * 0.028)}px "Instrument Sans", system-ui, sans-serif`;
      x.fillStyle = "rgba(255,255,255,.88)"; x.shadowColor = "rgba(0,0,0,.5)"; x.shadowBlur = out.width * 0.01;
      x.textAlign = "left"; x.textBaseline = "bottom";
      x.fillText(siteName, out.width * 0.035, out.height - out.width * 0.03);
    }
    return new Promise((resolve) => out.toBlob(resolve, "image/jpeg", 0.92));
  }
}
