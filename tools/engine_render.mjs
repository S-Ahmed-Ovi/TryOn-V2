// Render one product with the category adapters, headless, for checks and calibration.
//   node tools/engine_render.mjs <category> <model.glb> <tracking.json> <config.json|-> <out-prefix> [mirrored]
// Writes <out-prefix>.json (layers + erase capsules) and <out-prefix>-<i>.png (each RGBA layer).
// tools/engine_composite.py puts the layers on the photo.
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const WEB = path.join(ROOT, "src", "tryon", "web", "static");
const { parseGLB } = await import(path.join(WEB, "js", "soft3d", "glb.js"));
const { createAdapter } = await import(path.join(WEB, "engine", "engine.js"));

export function png(w, h, rgba) {
  const crcTable = new Int32Array(256).map((_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c; });
  const crc = (buf) => { let c = -1; for (const b of buf) c = crcTable[(c ^ b) & 255] ^ (c >>> 8); return (c ^ -1) >>> 0; };
  const chunk = (type, data) => {
    const t = Buffer.from(type), len = Buffer.alloc(4), c = Buffer.alloc(4);
    len.writeUInt32BE(data.length); c.writeUInt32BE(crc(Buffer.concat([t, data])));
    return Buffer.concat([len, t, data, c]);
  };
  const raw = Buffer.alloc((w * 4 + 1) * h);
  for (let y = 0; y < h; y++) { raw[y * (w * 4 + 1)] = 0; Buffer.from(rgba.buffer, rgba.byteOffset + y * w * 4, w * 4).copy(raw, y * (w * 4 + 1) + 1); }
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 6;
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr), chunk("IDAT", zlib.deflateSync(raw)), chunk("IEND", Buffer.alloc(0))]);
}

const loadFile = (file) => { const b = fs.readFileSync(file); return parseGLB(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)); };

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [category, glb, trackingFile, configFile, out, mirrored] = process.argv.slice(2);
  const tracking = JSON.parse(fs.readFileSync(trackingFile, "utf8"));
  const config = configFile === "-" ? null : JSON.parse(fs.readFileSync(configFile, "utf8"));
  const adapter = createAdapter(category, { loadModel: async (f) => loadFile(f) });
  const slots = category === "earrings" ? { pair: glb } : { main: glb };
  await adapter.load(slots, config);
  const w = tracking.w, h = tracking.h;
  const frame = adapter.render(tracking.tracking || { pose: tracking.pose, body: tracking.body }, w, h, { ss: 2, mirrored: mirrored === "mirrored" });
  const layers = frame.layers.map((l, i) => { fs.writeFileSync(`${out}-${i}.png`, png(l.w, l.h, l.data)); return { x: l.x, y: l.y, w: l.w, h: l.h, file: `${out}-${i}.png` }; });
  fs.writeFileSync(`${out}.json`, JSON.stringify({ status: frame.status, message: frame.message, layers, erase: frame.erase }, null, 1));
  console.log(frame.status, layers.length, "layer(s)");
}
