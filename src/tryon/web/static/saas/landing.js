// The hero's pair of sunglasses is a real 3D model, drawn by the same CPU renderer the try-on uses.
import { parseGLB } from "../js/soft3d/glb.js";
import { render, rotX, rotY, matMul3 } from "../js/soft3d/engine.js";

const canvas = document.getElementById("hero-canvas");
const ctx = canvas.getContext("2d");
const off = document.createElement("canvas");
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
let model = null, yaw = -32, drag = null, last = performance.now(), auto = !reduce;

function draw() {
  const w = canvas.width, h = canvas.height;
  const img = render(model, { pose: { R: matMul3(rotY(yaw), rotX(10)), t: [0, 0, -29] }, camera: { f: 1180, cx: w / 2, cy: h / 2, width: w, height: h }, ss: 2 });
  ctx.clearRect(0, 0, w, h);
  if (!img) return;
  off.width = img.w; off.height = img.h;
  off.getContext("2d").putImageData(new ImageData(img.data, img.w, img.h), 0, 0);
  ctx.drawImage(off, img.x, img.y);
}
function loop(t) {
  if (auto && !drag && model) { yaw = -32 + 34 * Math.sin(t / 1900); }
  if (model && t - last > 33) { draw(); last = t; }
  requestAnimationFrame(loop);
}
canvas.addEventListener("pointerdown", (e) => { canvas.setPointerCapture(e.pointerId); drag = { x: e.clientX, yaw }; auto = false; });
canvas.addEventListener("pointermove", (e) => { if (drag) { yaw = Math.max(-85, Math.min(85, drag.yaw + (e.clientX - drag.x) * 0.35)); } });
canvas.addEventListener("pointerup", () => { drag = null; });
canvas.addEventListener("pointercancel", () => { drag = null; });
fetch("/models3d/TO-AVI-01.glb").then((r) => r.arrayBuffer()).then(parseGLB).then((m) => { model = m; draw(); requestAnimationFrame(loop); }).catch(() => { canvas.closest("figure").hidden = true; });
