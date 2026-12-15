// Earrings. HONEST LIMITS: ears are not detected. Each earlobe is an estimated point on the tracked head (face.js,
// FACE_GEOMETRY.earlobe), so the earring follows head position, rotation and distance, but not the shopper's own ear shape.
// Each earring hangs straight down in the camera (gravity) unless the configuration says "rigid", turns with the head's yaw,
// and is hidden by a head shape when that ear turns away from the camera.
//
// Models: one model for both ears ("pair"; the right ear gets a mirrored copy unless options.mirror_right is false), or
// separate "left" / "right" models. Left and right are the WEARER'S ears.
import { render } from "../../js/soft3d/engine.js";
import { PoseSmoother } from "../../js/tracker.js";
import { BaseAdapter, nothing } from "../adapter.js";
import { CANONICAL_PER_REAL, FACE_GEOMETRY, cameraFor, headFrame, headPoint, occluderFor } from "../face.js";
import { bakeModel, mul3, rotY } from "../transform.js";

const HIDE_BEYOND_DEG = 60;          // an ear turned further away than this is not drawn at all

export class EarringsAdapter extends BaseAdapter {
  static id = "earrings";
  static tracker = "face";

  constructor(opts) { super(opts); this.smoother = new PoseSmoother(); this.models = { left: null, right: null }; }

  bake() {
    const s = this.sources, o = this.config.options || {};
    const left = s.left || s.pair || s.main || null;
    const right = s.right || s.pair || s.main || null;
    const mirrorRight = !s.right && o.mirror_right !== false;
    this.models = {
      left: left ? bakeModel(left, this.config) : null,
      right: right ? bakeModel(right, this.config, { mirrorX: mirrorRight }) : null,
    };
  }

  reset() { this.smoother.reset(); }

  /** Which ears to draw and where they are on the image. mirrored: the frame is a selfie mirror (wearer's left on image left). */
  ears(frame, mirrored) {
    const o = this.config.options || {};
    const which = o.ears || "both";
    const off = o.lobe_offset_cm || [0, 0, 0];
    const out = [];
    for (const side of ["left", "right"]) {
      if (which !== "both" && which !== side) continue;
      // canonical +x is image right; the wearer's left ear is on the image right unless the frame is mirrored
      const sx = (side === "left") !== !!mirrored ? 1 : -1;
      const lobe = [sx * (FACE_GEOMETRY.earlobe[0] + off[0]), FACE_GEOMETRY.earlobe[1] + off[1] + (this.adjust.lift ?? 0) * CANONICAL_PER_REAL, FACE_GEOMETRY.earlobe[2] + off[2]];
      out.push({ side, sx, lobe, away: sx * frame.yaw > HIDE_BEYOND_DEG });
    }
    return out;
  }

  render(tracking, width, height, opts = {}) {
    const p = tracking && tracking.pose;
    if (!p || !this.models.left && !this.models.right) return nothing("no_target");
    if (p.usable === false) return nothing("unusable", "Turn your face towards the camera.");
    const pose3d = opts.smooth && opts.now != null ? { ...p, matrix: this.smoother.update(p.matrix, opts.now / 1000) } : p;
    const fr = headFrame(pose3d);
    const o = this.config.options || {};
    const camera = cameraFor(width, height, pose3d.fov_y);
    const occluder = this.config.occlusion?.head === false ? undefined : [occluderFor(fr, FACE_GEOMETRY.sideHead), occluderFor(fr, FACE_GEOMETRY.face)];
    const layers = [];
    const scale = CANONICAL_PER_REAL * fr.scale * (this.adjust.size ?? 1);
    for (const ear of this.ears(fr, opts.mirrored)) {
      const model = this.models[ear.side];
      if (!model || ear.away) continue;
      const t = headPoint(fr, ear.lobe);
      const face = rotY(ear.sx * (o.face_angle_deg ?? 65));        // turn the earring's front outwards
      const R = o.hang === "rigid" ? mul3(fr.Ru, face) : mul3(rotY(fr.yaw), face);
      const img = render(model, { pose: { R, t, scale }, camera, occluder, ss: opts.ss ?? 2, exposure: opts.exposure ?? 1 });
      if (img) layers.push(img);
    }
    return { status: "ok", layers, erase: [], quality: "estimated" };
  }
}
