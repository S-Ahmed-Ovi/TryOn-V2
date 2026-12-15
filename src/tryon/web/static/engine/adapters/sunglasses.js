// Sunglasses: the original, calibrated placement (js/tryon3d.js), driven through the adapter interface.
// With the default configuration (pivot 0, scale 1, tilt 4 degrees) the result is pixel-identical to renderGlasses().
import { render } from "../../js/soft3d/engine.js";
import { HEAD, cameraFor } from "../../js/tryon3d.js";
import { PoseSmoother } from "../../js/tracker.js";
import { BaseAdapter, nothing } from "../adapter.js";
import { bakeModel, mul3, apply3, rotX } from "../transform.js";

export class SunglassesAdapter extends BaseAdapter {
  static id = "sunglasses";
  static tracker = "face";

  constructor(opts) { super(opts); this.smoother = new PoseSmoother(); this.model = null; }

  bake() {
    const src = this.sources.main || Object.values(this.sources)[0];
    this.model = src ? bakeModel(src, this.config) : null;
  }

  reset() { this.smoother.reset(); }

  placement(pose3d) {
    const m = pose3d.matrix, Rh = [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]], th = [m[3], m[7], m[11]];
    const a = this.adjust, k = HEAD.scale;
    const tilt = this.config?.options?.tilt_deg ?? HEAD.tilt;
    const anchor = [HEAD.anchor[0] + (a.shift ?? 0) * k, HEAD.anchor[1] + (a.lift ?? 0) * k, HEAD.anchor[2]];
    const o = apply3(Rh, anchor);
    return {
      pose: { R: mul3(Rh, rotX(tilt)), t: [o[0] + th[0], o[1] + th[1], o[2] + th[2]], scale: k * (a.size ?? 1) },
      occluder: this.config?.occlusion?.head === false ? undefined : { center: HEAD.occluder.center, radii: HEAD.occluder.radii, R: Rh, t: th },
    };
  }

  render(tracking, width, height, opts = {}) {
    const p = tracking && tracking.pose;
    if (!p || !this.model) return nothing("no_target");
    if (p.usable === false) return nothing("unusable", "Turn your face towards the camera.");
    const pose3d = opts.smooth && opts.now != null ? { ...p, matrix: this.smoother.update(p.matrix, opts.now / 1000) } : p;
    const { pose, occluder } = this.placement(pose3d);
    const img = render(this.model, { pose, camera: cameraFor(width, height, pose3d.fov_y), occluder, ss: opts.ss ?? 2, exposure: opts.exposure ?? 1 });
    return { status: "ok", layers: img ? [img] : [], erase: [] };
  }
}
