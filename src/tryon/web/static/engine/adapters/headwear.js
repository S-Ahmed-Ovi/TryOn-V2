// Caps and hats: rigidly attached to the tracked head (yaw, pitch, roll, position, depth, scale from the face's pose).
// The hat's pivot (configured per model) goes on the crown band - an estimated point above the brows, centred over the
// skull - and a hidden head shape (depth only) hides the inside back of the hat behind the head.
import { render } from "../../js/soft3d/engine.js";
import { PoseSmoother } from "../../js/tracker.js";
import { BaseAdapter, nothing } from "../adapter.js";
import { CANONICAL_PER_REAL, FACE_GEOMETRY, cameraFor, headFrame, occluderFor } from "../face.js";
import { bakeModel, mul3, apply3, rotX } from "../transform.js";

export class HeadwearAdapter extends BaseAdapter {
  static id = "headwear";
  static tracker = "face";

  constructor(opts) { super(opts); this.smoother = new PoseSmoother(); this.model = null; }

  bake() {
    const src = this.sources.main || Object.values(this.sources)[0];
    this.model = src ? bakeModel(src, this.config) : null;
  }

  reset() { this.smoother.reset(); }

  placement(pose3d) {
    const fr = headFrame(pose3d);
    const a = this.adjust, k = CANONICAL_PER_REAL;
    const o = this.config.options || {};
    const anchor = [FACE_GEOMETRY.crown[0] + (a.shift ?? 0) * k, FACE_GEOMETRY.crown[1] + (a.lift ?? 0) * k, FACE_GEOMETRY.crown[2]];
    const c = apply3(fr.R, anchor);
    const R = mul3(fr.R, rotX(FACE_GEOMETRY.crownPitch + (o.tilt_deg ?? 0)));
    return {
      pose: { R, t: [c[0] + fr.t[0], c[1] + fr.t[1], c[2] + fr.t[2]], scale: k * (a.size ?? 1) },
      occluder: this.config.occlusion?.head === false ? undefined : occluderFor(fr, FACE_GEOMETRY.fullHead, o.head_occluder_scale ?? 0.97),
      frame: fr,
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
