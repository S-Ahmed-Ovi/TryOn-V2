// Live-camera tracking in the shopper's browser (TryOn 3.1).
//
// MediaPipe Tasks Vision (Apache-2.0), vendored under /static/vendor/mediapipe-tasks-vision-1.3.0/ and loaded only when
// the shopper starts the live camera. It runs the SAME face and pose models as the server and its replies have the SAME
// shape (static/engine/headpose.js), so the adapters and the drawing do not change. Nothing leaves the device.
//
// Cost for the shopper, once (then cached by the browser): the WebAssembly runtime (~4.2 MB compressed) and the model
// (face ~3.6 MB; body 5-9 MB). Uses the GPU (WebGL2) when it can, otherwise the CPU.
import { bodyReply, faceReply } from "../engine/headpose.js";

export class BrowserTrackerError extends Error {}

/** Can this browser run it at all? (WebAssembly + a 2D canvas; the GPU is optional.) */
export function browserTrackingPossible() {
  return typeof WebAssembly === "object" && typeof WebAssembly.instantiate === "function";
}

let visionPromise = null;
async function loadVision(info) {
  if (!visionPromise) {
    visionPromise = (async () => {
      const vision = await import(info.vision_module);
      const fileset = await vision.FilesetResolver.forVisionTasks(info.wasm_base);   // runtime: wasm/vision_wasm_internal.js + .wasm
      return { vision, fileset };
    })();
    visionPromise.catch(() => { visionPromise = null; });
  }
  return visionPromise;
}

export class BrowserTracker {
  /** kind: "face" | "pose"; info: bootstrap.tracking (module, wasm and model addresses). */
  constructor(kind, info) {
    this.kind = kind;
    this.info = info;
    this.task = null;
    this.delegate = "";
    this.lastTs = 0;
    this.stats = { frames: 0, totalMs: 0 };
  }

  async init(onProgress = () => {}) {
    const model = this.kind === "pose" ? this.info.pose_model_url : this.info.face_model_url;
    if (!model || !this.info.vision_module) throw new BrowserTrackerError("Tracking in the browser is not available for this product.");
    if (!browserTrackingPossible()) throw new BrowserTrackerError("This browser cannot track the camera itself.");
    onProgress("runtime");
    const { vision, fileset } = await loadVision(this.info);
    onProgress("model");
    const common = { runningMode: "VIDEO" };
    const make = (delegate) => (this.kind === "pose"
      ? vision.PoseLandmarker.createFromOptions(fileset, { ...common, baseOptions: { modelAssetPath: model, delegate }, numPoses: 1,
          minPoseDetectionConfidence: 0.5, minPosePresenceConfidence: 0.5, minTrackingConfidence: 0.5, outputSegmentationMasks: false })
      : vision.FaceLandmarker.createFromOptions(fileset, { ...common, baseOptions: { modelAssetPath: model, delegate }, numFaces: 1,
          minFaceDetectionConfidence: 0.5, minFacePresenceConfidence: 0.5, minTrackingConfidence: 0.5,
          outputFacialTransformationMatrixes: true, outputFaceBlendshapes: false }));
    try {
      this.task = await make("GPU");
      this.delegate = "GPU";
    } catch {
      this.task = await make("CPU");                  // no WebGL2 / GPU refused: the CPU still works
      this.delegate = "CPU";
    }
  }

  /** Track one frame (a canvas: the same mirrored copy the server would get). Returns the server-shaped reply. */
  detect(source, seq) {
    if (!this.task) return { seq, ok: false, reason: "bad_frame" };
    const t0 = performance.now();
    this.lastTs = Math.max(Math.round(t0), this.lastTs + 1);          // strictly increasing, like the server's trackers
    const res = this.task.detectForVideo(source, this.lastTs);
    const ms = performance.now() - t0;
    this.stats.frames += 1; this.stats.totalMs += ms;
    if (this.kind === "pose") {
      const lm = res && res.landmarks && res.landmarks[0];
      return bodyReply(seq, lm || null, lm ? (res.worldLandmarks && res.worldLandmarks[0]) || null : null, ms);
    }
    if (!(res && res.faceLandmarks && res.faceLandmarks.length)) return { seq, ok: false, reason: "no_face" };
    const mats = res.facialTransformationMatrixes;
    return faceReply(seq, (mats && mats[0]) || [], source.width, source.height, ms);     // [] -> "unusable", as on the server
  }

  get averageMs() { return this.stats.frames ? this.stats.totalMs / this.stats.frames : 0; }

  close() {
    try { if (this.task) this.task.close(); } catch { /* already closed */ }
    this.task = null;
  }
}
