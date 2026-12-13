// Landing page, demo mode C: try a demo product on with your own camera. Runs ENTIRELY in the visitor's browser
// (MediaPipe for the web from our own origin + the same adapters the widget uses). It starts only after a click and the
// browser's camera permission, never uses the server's live tracking, and uploads nothing.
import { LiveTryOn } from "../js/live3d.js";
import { BrowserTracker, browserTrackingPossible } from "../js/browser_tracker.js";
import { createAdapter } from "../engine/engine.js";
import { parseGLB } from "../js/soft3d/glb.js";
import { decodeImage } from "../engine/compose.js";

const loadModel = (url) => fetch(url).then((r) => { if (!r.ok) throw new Error(url); return r.arrayBuffer(); }).then((b) => parseGLB(b, { decodeImage }));
let info = null, tracker = null, live = null;

export const cameraPossible = () => browserTrackingPossible() && !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);

/** Start the camera on `canvas` with the product (category, file, tracking config). onStatus(text) for the hint line. */
export async function startCamera(canvas, product, config, onStatus) {
  if (!info) info = await fetch("/api/landing/tracking").then((r) => r.json());
  if (!info.face_model_url) throw new Error("Camera try-on isn't available on this server.");
  onStatus("Getting the camera ready on your device. Nothing is uploaded…");
  if (!tracker) { tracker = new BrowserTracker("face", info); await tracker.init(); }
  const adapter = createAdapter(product.category, { loadModel });
  await adapter.load(product.category === "earrings" ? { pair: product.url } : { main: product.url }, config);
  if (!live) {
    live = new LiveTryOn(canvas, { onStatus: (state, detail) => onStatus({ starting: "Starting the camera…", no_face: "Look at the camera",
      unusable: detail || "Turn your face towards the camera", tracking: "Tracking in your browser. Nothing leaves your device." }[state] || "") });
  }
  live.useBrowser(tracker);
  live.setAdapter(adapter);
  live.siteName = "TryOn demo";
  await live.start();
}

export async function switchProduct(product, config) {
  if (!live || !live.running) return;
  const adapter = createAdapter(product.category, { loadModel });
  await adapter.load(product.category === "earrings" ? { pair: product.url } : { main: product.url }, config);
  live.setAdapter(adapter);
}

export function setAdjust(adjust) { if (live && live.adapter) live.adapter.setAdjust(adjust); }
export function stopCamera() { if (live) live.stop(); }
export const running = () => !!(live && live.running);
