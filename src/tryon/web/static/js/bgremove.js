// 3.2: "Remove plain background" for try-on images. Works on product photos taken on a plain (white, grey or coloured)
// background: the colour is read from the picture's border, and every pixel connected to the border whose colour is
// close to it becomes transparent; pixels at the boundary are made partly transparent so the edge stays smooth.
// It is NOT a general cut-out: busy or patterned backgrounds need a PNG made with a photo editor.
// Pure function on RGBA data, so it runs in the dashboard and in Node tests.

/** The background colour: the median of the border pixels. */
export function borderColour(data, w, h) {
  const rs = [], gs = [], bs = [];
  const push = (x, y) => { const o = (y * w + x) * 4; rs.push(data[o]); gs.push(data[o + 1]); bs.push(data[o + 2]); };
  const step = Math.max(1, Math.floor((w + h) / 400));
  for (let x = 0; x < w; x += step) { push(x, 0); push(x, h - 1); }
  for (let y = 0; y < h; y += step) { push(0, y); push(w - 1, y); }
  const med = (a) => a.sort((p, q) => p - q)[a.length >> 1];
  return [med(rs), med(gs), med(bs)];
}

/**
 * Make the plain background transparent, in place. tolerance: 0..100 (how different from the background colour a pixel
 * may be and still count as background). Returns { removed: fraction of pixels made transparent, colour }.
 */
export function removeBackground(data, w, h, tolerance = 18) {
  const bg = borderColour(data, w, h);
  const t = Math.max(1, tolerance) * 4.42;                     // 0..100 -> 0..442 (the largest RGB distance)
  const soft = t * 0.35;                                       // partly transparent band just outside the tolerance
  const dist = (o) => Math.hypot(data[o] - bg[0], data[o + 1] - bg[1], data[o + 2] - bg[2]);
  const seen = new Uint8Array(w * h);
  const stack = [];
  const seed = (x, y) => { const i = y * w + x; if (!seen[i] && dist(i * 4) <= t) { seen[i] = 1; stack.push(i); } };
  for (let x = 0; x < w; x++) { seed(x, 0); seed(x, h - 1); }
  for (let y = 0; y < h; y++) { seed(0, y); seed(w - 1, y); }
  let removed = 0;
  while (stack.length) {
    const i = stack.pop(), x = i % w, y = (i - x) / w;
    data[i * 4 + 3] = 0;
    removed++;
    if (x > 0) seed(x - 1, y);
    if (x < w - 1) seed(x + 1, y);
    if (y > 0) seed(x, y - 1);
    if (y < h - 1) seed(x, y + 1);
  }
  // soften: product pixels next to removed ones, still fairly close to the background colour, become partly transparent
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = y * w + x;
    if (seen[i]) continue;
    const near = (x > 0 && seen[i - 1]) || (x < w - 1 && seen[i + 1]) || (y > 0 && seen[i - w]) || (y < h - 1 && seen[i + w]);
    if (!near) continue;
    const d = dist(i * 4);
    if (d < t + soft) data[i * 4 + 3] = Math.round(data[i * 4 + 3] * Math.min(1, (d - t) / soft + 0.15));
  }
  return { removed: removed / (w * h), colour: bg };
}
