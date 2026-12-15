// The same JSON the server's trackers send, computed in the browser (3.1 browser-side tracking).
// Keep these functions identical to their Python twins - tests/js/headpose.test.mjs checks them against fixtures that
// tests/test_browser_tracking.py makes from the Python code:
//   headPose()  <->  tryon.vision.pose3d.head_pose      (face: facial transformation matrix -> pose)
//   bodyJson()  <->  tryon.vision.body.body_json         (clothing: pose landmarks -> body)
// so the category adapters and the tracking maths do not change whichever side tracked the camera.

export const FOV_Y_DEG = 63.0;
const MAX_YAW = 55.0, MAX_PITCH = 40.0, MAX_ROLL = 45.0;
const SHOULDERS = [11, 12], HIPS = [23, 24];
const MIN_VISIBILITY = 0.5;

const round = (x, n) => { const f = 10 ** n; const v = Math.round(x * f) / f; return Object.is(v, -0) ? 0 : v; };
const deg = (r) => (r * 180) / Math.PI;

/** A MediaPipe Matrix ({rows, columns, data}) or a 16-number array -> 16 numbers, row-major (translation in 3, 7, 11).
 *  The web build may hand the data over column-major; a rigid head pose has its translation in the last column and a
 *  bottom row of 0 0 0 1, which tells the two layouts apart. */
export function rowMajor(m) {
  const d = Array.from(m && m.data ? m.data : m || []);
  if (d.length !== 16) return null;
  const rowMajorLike = Math.abs(d[12]) < 1e-6 && Math.abs(d[13]) < 1e-6 && Math.abs(d[14]) < 1e-6 && Math.abs(d[15] - 1) < 1e-6;
  const colMajorLike = Math.abs(d[3]) < 1e-6 && Math.abs(d[7]) < 1e-6 && Math.abs(d[11]) < 1e-6 && Math.abs(d[15] - 1) < 1e-6;
  if (rowMajorLike || !colMajorLike) return d;
  return [d[0], d[4], d[8], d[12], d[1], d[5], d[9], d[13], d[2], d[6], d[10], d[14], d[3], d[7], d[11], d[15]];
}

function det3(R) {
  return R[0] * (R[4] * R[8] - R[5] * R[7]) - R[1] * (R[3] * R[8] - R[5] * R[6]) + R[2] * (R[3] * R[7] - R[4] * R[6]);
}

/** (yaw, pitch, roll) in degrees from a pure rotation R (row-major 3x3). Same conventions as pose3d.euler_degrees. */
export function eulerDegrees(R) {
  const fwd = [R[2], R[5], R[8]];                      // R[:, 2]
  const yaw = deg(Math.atan2(fwd[0], fwd[2]));
  const pitch = deg(Math.asin(Math.max(-1, Math.min(1, fwd[1]))));
  const up = [R[1], R[4], R[7]];                       // R[:, 1]
  const roll = deg(Math.atan2(-up[0], up[1]));
  return [yaw, pitch, roll];
}

/** pose3d.head_pose: the browser JSON, or null when the matrix is not a usable head pose. */
export function headPose(matrix, width, height) {
  const m = rowMajor(matrix);
  if (!m || !m.every(Number.isFinite)) return null;
  const R = [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]];
  const scale = Math.cbrt(Math.abs(det3(R)));
  if (!(scale > 0.5 && scale < 2.0) || m[11] >= 0) return null;
  const [yaw, pitch, roll] = eulerDegrees(R.map((v) => v / scale));
  return {
    matrix: m.map((x) => round(x, 5)),
    fov_y: FOV_Y_DEG,
    aspect: round(width / height, 5),
    yaw: round(yaw, 1), pitch: round(pitch, 1), roll: round(roll, 1),
    usable: Math.abs(yaw) <= MAX_YAW && Math.abs(pitch) <= MAX_PITCH && Math.abs(roll) <= MAX_ROLL,
  };
}

/** body.body_json: landmarks ({x, y, z, visibility}) and world landmarks -> the browser body JSON with a verdict. */
export function bodyJson(landmarks, world) {
  const lm = (landmarks || []).map((p) => [round(+p.x, 5), round(+p.y, 5), round(+p.z, 5), round(+(p.visibility ?? 1) || 0, 3)]);
  const wl = world ? world.map((p) => [round(+p.x, 4), round(+p.y, 4), round(+p.z, 4)]) : [];
  const out = { landmarks: lm, world: wl, usable: true };
  if (lm.length < 33) return { ...out, usable: false, reason: "Step back so your whole upper body is visible." };
  const vis = (ids) => ids.every((i) => lm[i][3] >= MIN_VISIBILITY);
  if (!vis(SHOULDERS)) return { ...out, usable: false, reason: "Make sure both shoulders are in view." };
  if (!vis(HIPS)) return { ...out, usable: false, reason: "Step back so your hips are in view too." };
  if (Math.abs(lm[11][0] - lm[12][0]) < 0.04) return { ...out, usable: false, reason: "Turn to face the camera." };
  return out;
}

/** The live reply the server's process_frame / process_body_frame would send for this result. */
export function faceReply(seq, matrix, width, height, ms) {
  if (matrix == null) return { seq, ok: false, reason: "no_face" };
  const pose = headPose(matrix, width, height);
  if (!pose) return { seq, ok: false, reason: "unusable" };
  return { seq, ok: pose.usable, ...(pose.usable ? {} : { reason: "unusable" }), pose, ms: round(ms, 1) };
}

export function bodyReply(seq, landmarks, world, ms) {
  if (!landmarks) return { seq, ok: false, reason: "no_body" };
  const body = bodyJson(landmarks, world);
  const ok = !!body.usable;
  return { seq, ok, ...(ok ? {} : { reason: "unusable", message: body.reason || "" }), body, ms: round(ms, 1) };
}
