// Browser-only: draw an adapter's result onto a 2D canvas context (the camera frame or the photo).
// Layers are straight-alpha RGBA rectangles; `erase` capsules (clothing: arms in front of the garment) are cut out of
// every layer before it is drawn, so the shopper's own arms show through.

const scratch = { layer: null };

export function compose(ctx, frame, { shadow = true } = {}) {
  if (!frame || !frame.layers || !frame.layers.length) return;
  const W = ctx.canvas.width;
  for (const img of frame.layers) {
    let L = scratch.layer;
    if (!L) L = scratch.layer = document.createElement("canvas");
    if (L.width !== img.w || L.height !== img.h) { L.width = img.w; L.height = img.h; }
    const lx = L.getContext("2d");
    lx.globalCompositeOperation = "source-over";
    lx.putImageData(new ImageData(img.data, img.w, img.h), 0, 0);
    if (frame.erase && frame.erase.length) {
      lx.globalCompositeOperation = "destination-out";
      lx.lineCap = "round";
      lx.strokeStyle = "#000";
      for (const c of frame.erase) {
        lx.lineWidth = 2 * c.r;
        lx.beginPath();
        lx.moveTo(c.a[0] - img.x, c.a[1] - img.y);
        lx.lineTo(c.b[0] - img.x + 0.01, c.b[1] - img.y);
        lx.stroke();
      }
      lx.globalCompositeOperation = "source-over";
    }
    ctx.save();
    if (shadow) {
      ctx.shadowColor = "rgba(8, 10, 9, .30)";
      ctx.shadowBlur = W * 0.012;
      ctx.shadowOffsetY = W * 0.006;
    }
    ctx.drawImage(L, img.x, img.y);
    ctx.restore();
  }
}

/** Decode a texture embedded in a .glb for the CPU renderer (largest side capped, so phones stay fast). */
export async function decodeImage(bytes, mimeType, maxSide = 1024) {
  const bmp = await createImageBitmap(new Blob([bytes], { type: mimeType || "image/png" }));
  const k = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
  const w = Math.max(1, Math.round(bmp.width * k)), h = Math.max(1, Math.round(bmp.height * k));
  const c = typeof OffscreenCanvas !== "undefined" ? new OffscreenCanvas(w, h) : Object.assign(document.createElement("canvas"), { width: w, height: h });
  const x = c.getContext("2d");
  x.drawImage(bmp, 0, 0, w, h);
  const d = x.getImageData(0, 0, w, h);
  bmp.close && bmp.close();
  return { width: w, height: h, data: d.data };
}
