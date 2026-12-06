// Head-space helpers shared by the face adapters (sunglasses, headwear, earrings).
//
// The server sends MediaPipe's facial transformation matrix: a row-major 4x4 that moves the canonical head (centimetres,
// +x image right, +y up, +z out of the face) into the camera (OpenGL convention), for a virtual camera with a 63 degree
// vertical field of view. The canonical head is ~1.15 x a real head, so real-size models are drawn 1.15 x bigger.
//
// Canonical coordinates used below were read from MediaPipe's own canonical face mesh
// (geometry_pipeline_metadata_landmarks.binarypb inside face_landmarker.task), e.g. forehead top #10 = (0, 8.26, 4.48),
// face-oval point in front of the ear #234 = (-7.66, 0.67, -2.44). Points that are NOT on the face mesh (the top and back of
// the head, the earlobes) are estimates, calibrated on real portraits; they are labelled as such.
import { apply3 } from "./transform.js";

export const CANONICAL_PER_REAL = 1.15;

export const FACE_GEOMETRY = {
  // the glasses' calibrated "hidden head" (unchanged from tryon3d.js): good for the sides of the head at eye/ear level
  sideHead: { center: [0, 1.5, -9.8], radii: [8.4, 12.5, 10.5] },
  // a fuller head shape for hats: forehead surface at z ~ 4.6 at crown-band height, ~22 cm (canonical) deep, top at y ~ 18
  fullHead: { center: [0, 3.0, -6.2], radii: [8.9, 15.0, 11.2] },
  // the front of the face (cheeks, jaw, nose): hides the far earlobe once the head turns away
  face: { center: [0, -1.0, 0.5], radii: [6.2, 9.5, 6.8] },
  // ESTIMATED: the crown band (where a hat's opening sits): above the brows, centred over the skull
  crown: [0, 6.3, -6.0],
  crownPitch: -9,                 // degrees; the band is lower at the back than at the forehead
  // ESTIMATED: earlobe piercing points, image-right ear first; ~1.8 cm (real) below and ~1 cm behind face-oval point #234/#454
  earlobe: [7.55, -1.45, -3.55],
};

export function cameraFor(width, height, fovY = 63) {
  const f = (height / 2) / Math.tan((fovY * Math.PI) / 360);
  return { f, cx: width / 2, cy: height / 2, width, height };
}

/** { R (with the head's scale), t, scale, yaw, Ru (pure rotation) } from the server's pose. */
export function headFrame(pose3d) {
  const m = pose3d.matrix;
  const R = [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]];
  const t = [m[3], m[7], m[11]];
  const det = R[0] * (R[4] * R[8] - R[5] * R[7]) - R[1] * (R[3] * R[8] - R[5] * R[6]) + R[2] * (R[3] * R[7] - R[4] * R[6]);
  const scale = Math.cbrt(Math.abs(det)) || 1;
  const Ru = R.map((v) => v / scale);
  // the head's forward axis (+z) in the camera; yaw > 0 = face turned towards image right
  const yaw = Math.atan2(Ru[2], Ru[8]) * 180 / Math.PI;
  return { R, t, scale, Ru, yaw };
}

/** A canonical-head point (cm) in camera space. */
export function headPoint(frame, p) {
  const q = apply3(frame.R, p);
  return [q[0] + frame.t[0], q[1] + frame.t[1], q[2] + frame.t[2]];
}

export function occluderFor(frame, shape, scale = 1) {
  return { center: shape.center, radii: shape.radii.map((r) => r * scale), R: frame.R, t: frame.t };
}
