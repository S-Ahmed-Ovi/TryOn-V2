// Applies a tracking configuration to a parsed model (parseGLB result), giving a new model whose coordinates are in the
// category's anchor frame, in metres. Mirrors tryon.platform.tracking.apply() on the server - keep the two identical:
//
//   p_m      = UNITS[units] * p_file
//   p_anchor = R(rotation) * ((p_m - pivot) * scale) + offset          R = Rz * Ry * Rx (X applied first)
//
// mirrorX: also negate x (used for the second earring of a pair); the triangle winding is flipped so faces stay outward.

export const UNITS = { m: 1, cm: 0.01, mm: 0.001, in: 0.0254 };

export function rotationMatrix([rx, ry, rz]) {
  const r = Math.PI / 180;
  const cx = Math.cos(rx * r), sx = Math.sin(rx * r), cy = Math.cos(ry * r), sy = Math.sin(ry * r), cz = Math.cos(rz * r), sz = Math.sin(rz * r);
  // Rz * Ry * Rx, row-major
  return [
    cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx,
    sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx,
    -sy, cy * sx, cy * cx,
  ];
}

export function bakeModel(model, config, { mirrorX = false } = {}) {
  const k = UNITS[config.units] ?? 1;
  const [px, py, pz] = config.pivot || [0, 0, 0];
  const [ox, oy, oz] = config.offset || [0, 0, 0];
  const s = config.scale ?? 1;
  const R = rotationMatrix(config.rotation || [0, 0, 0]);
  const mx = mirrorX ? -1 : 1;
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  const parts = model.parts.map((p) => {
    const P = new Float32Array(p.positions.length), N = new Float32Array(p.normals.length);
    for (let i = 0; i < P.length; i += 3) {
      const x = (p.positions[i] * k - px) * s, y = (p.positions[i + 1] * k - py) * s, z = (p.positions[i + 2] * k - pz) * s;
      const X = (R[0] * x + R[1] * y + R[2] * z + ox) * mx, Y = R[3] * x + R[4] * y + R[5] * z + oy, Z = R[6] * x + R[7] * y + R[8] * z + oz;
      P[i] = X; P[i + 1] = Y; P[i + 2] = Z;
      const nx = p.normals[i], ny = p.normals[i + 1], nz = p.normals[i + 2];
      N[i] = (R[0] * nx + R[1] * ny + R[2] * nz) * mx; N[i + 1] = R[3] * nx + R[4] * ny + R[5] * nz; N[i + 2] = R[6] * nx + R[7] * ny + R[8] * nz;
      if (X < lo[0]) lo[0] = X; if (Y < lo[1]) lo[1] = Y; if (Z < lo[2]) lo[2] = Z;
      if (X > hi[0]) hi[0] = X; if (Y > hi[1]) hi[1] = Y; if (Z > hi[2]) hi[2] = Z;
    }
    let indices = p.indices;
    if (mirrorX) {
      indices = new Uint32Array(p.indices.length);
      for (let t = 0; t < indices.length; t += 3) { indices[t] = p.indices[t]; indices[t + 1] = p.indices[t + 2]; indices[t + 2] = p.indices[t + 1]; }
    }
    return { ...p, positions: P, normals: N, indices, material: { ...p.material }, _cam: undefined, _nrm: undefined, _scr: undefined };
  });
  return { parts, bounds: { min: lo, max: hi }, info: model.info };
}

// ── small 3x3 helpers (row-major) ─────────────────────────────────────────
export const mul3 = (a, b) => {
  const o = new Array(9);
  for (let r = 0; r < 3; r++) for (let c = 0; c < 3; c++) o[r * 3 + c] = a[r * 3] * b[c] + a[r * 3 + 1] * b[3 + c] + a[r * 3 + 2] * b[6 + c];
  return o;
};
export const apply3 = (R, v) => [R[0] * v[0] + R[1] * v[1] + R[2] * v[2], R[3] * v[0] + R[4] * v[1] + R[5] * v[2], R[6] * v[0] + R[7] * v[1] + R[8] * v[2]];
export const rotX = (deg) => { const c = Math.cos(deg * Math.PI / 180), s = Math.sin(deg * Math.PI / 180); return [1, 0, 0, 0, c, -s, 0, s, c]; };
export const rotY = (deg) => { const c = Math.cos(deg * Math.PI / 180), s = Math.sin(deg * Math.PI / 180); return [c, 0, s, 0, 1, 0, -s, 0, c]; };
export const rotZ = (deg) => { const c = Math.cos(deg * Math.PI / 180), s = Math.sin(deg * Math.PI / 180); return [c, -s, 0, s, c, 0, 0, 0, 1]; };
export const diag3 = (x, y, z) => [x, 0, 0, 0, y, 0, 0, 0, z];
