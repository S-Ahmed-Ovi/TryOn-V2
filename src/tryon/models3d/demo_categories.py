"""Simple procedural demo models for the non-eyewear categories:  python -m tryon models3d demo-categories

They exist so every rendering adapter can be tried and tested without waiting for real product models. They are honest
placeholders (plain parametric shapes), stored with the platform demo library in data/demo_models/, and each one is written
in its own convenient frame on purpose: the tracking configuration (tryon.platform.tracking) is what places it, exactly
like a merchant's model.

    caps / hats   metres, origin at the centre of the head opening, +y up, brim towards +z
    earrings      metres, origin at the piercing point, hanging towards -y, decorative face towards +z
    garments      metres, origin at the top centre of the garment, hanging towards -y, front towards +z
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from tryon.models3d.meshutil import hex_linear, vertex_normals
from tryon.models3d.glb import write_glb
from tryon.platform import tracking


def _grid(rings: list[np.ndarray], closed: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """Stitch rings of equal length (k points each) into a surface."""
    k = len(rings[0])
    v = np.concatenate(rings)
    faces = []
    for r in range(len(rings) - 1):
        for j in range(k if closed else k - 1):
            a, b = r * k + j, r * k + (j + 1) % k
            c, d = a + k, b + k
            faces += [(a, c, b), (b, c, d)]
    return v, np.array(faces, np.int64)


def _part(name: str, v: np.ndarray, f: np.ndarray, material: int) -> dict:
    return {"name": name, "v": v, "n": vertex_normals(v, f), "f": f, "material": material}


def _mat(name: str, hex_: str, metal: float = 0.0, rough: float = 0.8, alpha: float = 1.0, double: bool = False) -> dict:
    m = {"name": name, "pbrMetallicRoughness": {"baseColorFactor": [*map(float, hex_linear(hex_)), alpha],
                                                 "metallicFactor": metal, "roughnessFactor": rough}}
    if alpha < 1:
        m["alphaMode"] = "BLEND"
    if double:
        m["doubleSided"] = True
    return m


def _flip(f: np.ndarray) -> np.ndarray:
    return f[:, ::-1].copy()


# ── headwear ──────────────────────────────────────────────────────────────
def _shade(n: int, value: float = 1.0) -> np.ndarray:
    return np.full((n, 4), value, np.float32)


def baseball_cap(color="#cfc3a8", brim_color=None, stitch="#4a4438") -> tuple[list[dict], list[dict]]:
    """A six-panel cap: structured crown with panel seams, eyelets and a button, and a curved, stitched brim.

    Inner opening 17.6 x 20.4 cm (size ~58). Seams, stitching and eyelets are vertex colours (multipliers of the fabric
    colour), so the model stays one simple mesh per part.
    """
    brim_color = brim_color or color
    k, rx, rz, h = 216, 0.088, 0.102, 0.100
    t = np.linspace(0, 2 * np.pi, k, endpoint=False)
    outer, inner, shade = [], [], []
    elev = np.linspace(0, np.pi / 2, 40)
    seams = np.arange(6) * np.pi / 3                         # centre-front seam at t = 0, then every 60 degrees
    dt = np.abs((t[:, None] - seams[None, :] + np.pi) % (2 * np.pi) - np.pi).min(1)
    for i, a in enumerate(elev):
        s, c = math.sin(a), math.cos(a)
        c = c ** 0.82                                        # fuller, more structured panels than a plain dome
        front = 1 + 0.06 * np.cos(t) * s                     # taller in front, lower at the back
        outer.append(np.c_[rx * c * np.sin(t), h * s * front, rz * c * np.cos(t)])
        inner.append(np.c_[rx * 0.985 * c * np.sin(t), h * 0.985 * s * front, rz * 0.985 * c * np.cos(t)])
        g = np.ones(k)
        g -= 0.28 * np.exp(-(dt / 0.022) ** 2)               # the seams
        shade.append(g)
    outer[-1] = np.repeat(outer[-1].mean(0, keepdims=True), k, 0)
    inner[-1] = np.repeat(inner[-1].mean(0, keepdims=True), k, 0)
    vo, fo = _grid(outer)
    vi, fi = _grid(inner)
    sh = np.concatenate(shade)
    # eyelets: a small dark ring in the upper middle of each panel
    ey_dirs = seams + np.pi / 6
    pts = vo / np.linalg.norm(vo, axis=1, keepdims=True)
    for d in ey_dirs:
        a = 1.08
        cen = np.array([rx * math.cos(a) ** 0.82 * math.sin(d), h * math.sin(a), rz * math.cos(a) ** 0.82 * math.cos(d)])
        cen = cen / np.linalg.norm(cen)
        ang = np.arccos(np.clip(pts @ cen, -1, 1))
        sh = sh * (1 - 0.75 * np.exp(-((ang - 0.030) / 0.010) ** 2)) * (1 - 0.6 * (ang < 0.022))
    st_rgb = hex_linear(stitch) / np.maximum(hex_linear(color), 1e-3)
    col = np.ones((len(vo), 4), np.float32)
    lift = np.clip(sh - 1, 0, None)                          # where stitching brightens, move towards the thread colour
    dark = np.clip(sh, 0, 1)
    col[:, :3] = dark[:, None] * (1 + lift[:, None] * (np.minimum(st_rgb, 6) - 1))
    # brim: a curved peak, drooping at the sides, with rows of stitching
    brim_rings, brim_shade = [], []
    u = np.linspace(-0.37 * np.pi, 0.37 * np.pi, 121)
    rows = np.linspace(0.0, 1.0, 40)
    for s in rows:
        reach = rz + s * 0.074
        x = (rx + s * 0.016) * np.sin(u)
        z = reach * np.cos(u)
        z = np.maximum(z, rz * np.cos(u))
        y = 0.002 - 0.002 * s - 0.008 * (s ** 2) - 0.006 * (x / 0.1) ** 2 * (0.3 + s)
        brim_rings.append(np.c_[x, y, z])
        g = np.ones(len(u))
        for row in (0.36, 0.52, 0.68, 0.84):
            g += 0.5 * math.exp(-((s - row) / 0.02) ** 2)
        g *= 1 - 0.25 * math.exp(-((s - 0.985) / 0.02) ** 2)  # the bound edge
        brim_shade.append(g)
    vb, fb = _grid(brim_rings, closed=False)
    bs = np.concatenate(brim_shade)
    st_b = hex_linear(stitch) / np.maximum(hex_linear(brim_color), 1e-3)
    cb = np.ones((len(vb), 4), np.float32)
    cb[:, :3] = (1 + np.clip(bs - 1, 0, None)[:, None] * (np.minimum(st_b, 6) - 1)) * np.clip(bs, 0, 1)[:, None]
    vb2 = vb - [0, 0.0035, 0]
    fb2 = _flip(fb) + len(vb)
    cb2 = np.full_like(cb, 0.95)                             # the underside, in shadow
    cb2[:, 3] = 1
    button = []
    tb = np.linspace(0, 2 * np.pi, 32, endpoint=False)
    top = h * 1.0
    for a in np.linspace(0, np.pi / 2, 8):
        button.append(np.c_[0.0085 * math.cos(a) * np.sin(tb), np.full(32, top - 0.001 + 0.0045 * math.sin(a)), 0.0085 * math.cos(a) * np.cos(tb)])
    button[-1] = np.repeat(button[-1].mean(0, keepdims=True), 32, 0)
    vbt, fbt = _grid(button)
    parts = [{**_part("crown", vo, _flip(fo), 0), "c": col}, _part("lining", vi, fi, 1),
             {**_part("brim", np.r_[vb, vb2], np.r_[fb, fb2], 2), "c": np.r_[cb, cb2]}, _part("button", vbt, _flip(fbt), 0)]
    mats = [_mat("twill", color, rough=0.92), _mat("lining", "#1d1f24", rough=0.95), _mat("brim", brim_color, rough=0.9, double=True)]
    return parts, mats


def bucket_hat(color="#c9b48a") -> tuple[list[dict], list[dict]]:
    k = 72
    t = np.linspace(0, 2 * np.pi, k, endpoint=False)
    rings = []
    prof = [(0.000, 1.00), (0.030, 0.99), (0.060, 0.96), (0.085, 0.90), (0.098, 0.78), (0.104, 0.55), (0.106, 0.0)]
    for y, s in prof:
        rings.append(np.c_[0.090 * s * np.sin(t), np.full(k, y), 0.103 * s * np.cos(t)])
    rings[-1] = np.repeat(rings[-1].mean(0, keepdims=True), k, 0)
    vc, fc = _grid(rings)
    brim = []
    for s, y in ((0.0, 0.0), (0.4, -0.012), (0.7, -0.024), (1.0, -0.038)):
        brim.append(np.c_[(0.090 + s * 0.06) * np.sin(t), np.full(k, y), (0.103 + s * 0.06) * np.cos(t)])
    vb, fb = _grid(brim)
    band = [np.c_[0.0905 * np.sin(t), np.full(k, y), 0.1035 * np.cos(t)] for y in (0.004, 0.026)]
    vband, fband = _grid(band)
    parts = [_part("crown", vc, _flip(fc), 0), _part("brim", vb, fb, 0), _part("band", vband, _flip(fband), 1)]
    return parts, [_mat("cotton", color, rough=0.95, double=True), _mat("band", "#3b2f22", rough=0.7, double=True)]


# ── earrings ──────────────────────────────────────────────────────────────
def _torus(R: float, r: float, centre, nu=64, nv=14, plane="xy") -> tuple[np.ndarray, np.ndarray]:
    u = np.linspace(0, 2 * np.pi, nu, endpoint=False)
    rings = []
    for v in np.linspace(0, 2 * np.pi, nv, endpoint=False):
        rad = R + r * math.cos(v)
        off = r * math.sin(v)
        if plane == "xy":
            rings.append(np.c_[rad * np.cos(u), rad * np.sin(u), np.full(nu, off)] + centre)
        else:
            rings.append(np.c_[rad * np.cos(u), np.full(nu, off), rad * np.sin(u)] + centre)
    v_, _ = _grid(rings + [rings[0]], closed=True)
    v_ = v_[: nv * nu]
    f = []
    for i in range(nv):
        for j in range(nu):
            a, b = i * nu + j, i * nu + (j + 1) % nu
            c, d = ((i + 1) % nv) * nu + j, ((i + 1) % nv) * nu + (j + 1) % nu
            f += [(a, b, c), (b, d, c)]
    return v_, np.array(f, np.int64)


def _sphere(r: float, centre, n=16, squash=(1, 1, 1)) -> tuple[np.ndarray, np.ndarray]:
    t = np.linspace(0, 2 * np.pi, n * 2, endpoint=False)
    rings = []
    for a in np.linspace(-np.pi / 2, np.pi / 2, n):
        rings.append(np.c_[r * squash[0] * math.cos(a) * np.cos(t), np.full(len(t), r * squash[1] * math.sin(a)),
                           r * squash[2] * math.cos(a) * np.sin(t)] + centre)
    rings[0] = np.repeat(rings[0].mean(0, keepdims=True), len(t), 0)
    rings[-1] = np.repeat(rings[-1].mean(0, keepdims=True), len(t), 0)
    v, f = _grid(rings)
    return v, _flip(f)


def hoop_earring(color="#d4a94f") -> tuple[list[dict], list[dict]]:
    v, f = _torus(0.0145, 0.0014, np.array([0, -0.0145, 0]), plane="xy")
    return [_part("hoop", v, _flip(f), 0)], [_mat("gold", color, metal=1.0, rough=0.25)]


def drop_earring() -> tuple[list[dict], list[dict]]:
    v1, f1 = _sphere(0.0025, [0, -0.0015, 0])
    chain = []
    for i in range(5):
        cv, cf = _torus(0.0016, 0.00035, np.array([0, -0.005 - i * 0.0028, 0]), nu=20, nv=6, plane="xy" if i % 2 else "yz")
        chain.append((cv, cf))
    vg, fg = _sphere(0.0062, [0, -0.026, 0], n=18, squash=(0.85, 1.35, 0.6))
    vc = np.concatenate([c[0] for c in chain])
    offs = np.cumsum([0] + [len(c[0]) for c in chain[:-1]])
    fc = np.concatenate([c[1] + o for c, o in zip(chain, offs)])
    parts = [_part("stud", v1, f1, 0), _part("chain", vc, _flip(fc), 0), _part("gem", vg, fg, 1)]
    return parts, [_mat("gold", "#d9ad5b", metal=1.0, rough=0.22), _mat("pearl", "#eee5d6", rough=0.32)]


# ── garments ──────────────────────────────────────────────────────────────
def _garment(profile: list[tuple[float, float, float]], k=64) -> tuple[np.ndarray, np.ndarray]:
    """profile: (y, half_width, half_depth) from top to bottom."""
    t = np.linspace(0, 2 * np.pi, k, endpoint=False)
    rings = [np.c_[w * np.sin(t), np.full(k, y), d * np.cos(t)] for y, w, d in profile]
    return _grid(rings)


def a_line_dress(color="#7d2338") -> tuple[list[dict], list[dict]]:
    """Sleeveless A-line dress on a reference body (shoulder joints 36 cm apart, shoulder joints to hip joints 48 cm):
    fitted bodice, a waist seam, and a skirt that falls in soft folds towards the hem. Fold shadows are vertex colours."""
    prof = [(-0.04, 0.150, 0.085), (-0.10, 0.165, 0.110), (-0.18, 0.160, 0.115), (-0.28, 0.140, 0.095), (-0.36, 0.135, 0.090),
            (-0.46, 0.170, 0.110), (-0.60, 0.215, 0.135), (-0.78, 0.260, 0.160), (-0.95, 0.300, 0.180)]
    ys = np.array([p_[0] for p_ in prof])
    from scipy.ndimage import gaussian_filter1d
    fine = np.linspace(ys[0], ys[-1], 90)
    hw = gaussian_filter1d(np.interp(-fine, -ys, [p_[1] for p_ in prof]), 5, mode="nearest")
    hd = gaussian_filter1d(np.interp(-fine, -ys, [p_[2] for p_ in prof]), 5, mode="nearest")
    k = 144
    t = np.linspace(0, 2 * np.pi, k, endpoint=False)
    rings, shade = [], []
    for y, w, d in zip(fine, hw, hd):
        fall = float(np.clip((-y - 0.37) / 0.58, 0, 1))      # 0 at the waist, 1 at the hem
        wave = np.sin(t * 11 + 0.6 * np.sin(t * 3))
        amp = 0.016 * fall ** 1.2
        r = 1 + amp * wave / max(w, d)
        ring = np.c_[w * r * np.sin(t), np.full(k, y) - 0.012 * fall ** 2 * (0.5 + 0.5 * np.cos(t * 11)), d * r * np.cos(t)]
        # a scooped neckline front and back, and armholes at the sides, fading out below the bust
        top = float(np.clip((y + 0.13) / 0.09, 0, 1))
        ring[:, 1] -= top * (0.075 * np.abs(np.cos(t)) ** 5 + 0.085 * np.abs(np.sin(t)) ** 10)
        rings.append(ring)
        g = 1 - 0.22 * fall * (0.5 - 0.5 * wave)              # darker in the folds' valleys
        if abs(y + 0.36) < 0.006:                            # the waist seam
            g = g * 0.72
        if y > -0.055:                                       # the neckline facing
            g = g * 0.9
        shade.append(g)
    v, f = _grid(rings)
    c = np.ones((len(v), 4), np.float32)
    c[:, :3] = np.concatenate(shade)[:, None]
    straps = []
    for side in (-1, 1):
        sv, sf = _garment([(0.004, 0.016, 0.006), (-0.045, 0.018, 0.007)], k=16)
        sv = sv + [side * 0.112, 0, 0.004]
        straps.append((sv, sf))
    vs = np.concatenate([s_[0] for s_ in straps])
    fs = np.concatenate([straps[0][1], straps[1][1] + len(straps[0][0])])
    return [{**_part("dress", v, f, 0), "c": c}, _part("straps", vs, fs, 0)], [_mat("crepe", color, rough=0.8, double=True)]


def tank_top(color="#e8e4dc") -> tuple[list[dict], list[dict]]:
    prof = [(-0.03, 0.150, 0.080), (-0.08, 0.175, 0.105), (-0.18, 0.170, 0.110), (-0.30, 0.160, 0.102), (-0.42, 0.165, 0.104),
            (-0.54, 0.172, 0.108)]
    v, f = _garment(prof)
    straps = []
    for side in (-1, 1):
        sv, sf = _garment([(0.0, 0.03, 0.014), (-0.035, 0.034, 0.016)], k=12)
        straps.append((sv + [side * 0.105, 0, 0], sf))
    vs = np.concatenate([s[0] for s in straps])
    fs = np.concatenate([straps[0][1], straps[1][1] + len(straps[0][0])])
    return [_part("top", v, f, 0), _part("straps", vs, fs, 0)], [_mat("jersey", color, rough=0.95, double=True)]


def fitted_knit(color="#d6c9b1") -> tuple[list[dict], list[dict]]:
    """A fitted, sleeveless crew-neck knit for a head-and-shoulders form, on the reference body (shoulder joints 36 cm
    apart). Origin at the top centre (the shoulder line), like the other garments. Rib texture, collar and hem bands are
    vertex colours; a few soft drag folds at the waist are in the geometry."""
    # superellipse sections (cm, relative to the shoulder joints): y, half width, half depth, centre z, squareness
    prof = [(6.0, 7.3, 6.5, -0.45, 2.15), (5.2, 8.6, 6.9, -0.35, 2.3), (3.4, 11.5, 7.9, -0.2, 2.5), (1.4, 15.5, 8.7, 0.0, 2.8),
            (-0.6, 17.5, 9.4, 0.2, 2.9), (-3.0, 18.3, 10.0, 0.5, 2.7), (-6.5, 18.1, 10.8, 0.9, 2.5), (-11.5, 17.4, 11.2, 1.2, 2.4),
            (-17.5, 16.4, 10.9, 1.1, 2.3), (-23.5, 15.8, 10.4, 0.8, 2.3), (-27.0, 15.7, 10.4, 0.7, 2.3), (-28.5, 15.9, 10.5, 0.7, 2.3)]
    from scipy.ndimage import gaussian_filter1d
    ys = np.array([p_[0] for p_ in prof])
    fine = np.linspace(ys[0], ys[-1], 120)
    cols = [gaussian_filter1d(np.interp(-fine, -ys, [p_[j] for p_ in prof]), 4, mode="nearest") for j in range(1, 5)]
    k = 200
    t = np.linspace(0, 2 * np.pi, k, endpoint=False)
    sn, cs = np.sin(t), np.cos(t)
    rings, shade = [], []
    for i, (y, hw, hd, zc, n) in enumerate(zip(fine, *cols)):
        x = hw * np.sign(sn) * np.abs(sn) ** (2 / n)
        z = zc + hd * np.sign(cs) * np.abs(cs) ** (2 / n)
        depth = y - ys[0]                                   # cm below the collar
        if y < -12:                                         # soft drag folds towards the waist, mostly at the sides
            amp = 0.35 * np.clip((-12 - y) / 14, 0, 1) * (0.4 + 0.6 * np.abs(sn))
            fold = amp * np.sin(t * 9 + y * 0.35)
            x, z = x + fold * sn, z + fold * cs
        rings.append(np.c_[x, np.full(k, y), z])
        rib = np.ones(k)
        band = depth < 1.6 or y < -26.3                     # collar and hem: deeper rib, a little darker
        g = rib * (0.88 if band else 1.0)
        if abs(depth - 1.6) < 0.12 or abs(y + 26.3) < 0.12:  # the linking line where a band joins the body
            g = g * 0.7
        shade.append(g)
    v = np.concatenate(rings) * 0.01 * (36.0 / 29.7)       # cm on the form -> metres on the reference body
    v[:, 1] -= v[:, 1].max()                                # origin at the top centre
    f = _grid([v[i * k:(i + 1) * k] for i in range(len(rings))])[1]
    c = np.ones((len(v), 4), np.float32)
    c[:, :3] = np.concatenate(shade)[:, None]
    # the collar's turned edge: a thin roll so the neckline has thickness
    roll = []
    for a in np.linspace(0, np.pi, 10):
        r = 0.0035
        x = (cols[0][0] * 0.01 * (36 / 29.7) + r * math.sin(a)) * np.sign(sn) * np.abs(sn) ** (2 / cols[3][0])
        zz = (cols[2][0] + (cols[1][0] + 100 * r * math.sin(a)) * np.sign(cs) * np.abs(cs) ** (2 / cols[3][0])) * 0.01 * (36 / 29.7)
        roll.append(np.c_[x, np.full(k, r * math.cos(a) - r), zz])
    vr, fr = _grid(roll)
    return [{**_part("body", v, f, 0), "c": c}, {**_part("collar", vr, fr, 0), "c": _shade(len(vr), 0.85)}], \
        [_mat("merino", color, rough=0.97, double=True)]


DEMOS = [
    # sku, name, category, builder, config overrides
    ("CAP-DEMO-01", "Demo six panel cap (stone)", "headwear", lambda: baseball_cap(), {"pivot": [0.0, 0.0, 0.0], "rotation": [12.0, 0.0, 0.0], "scale": 1.06,
                                                                              "offset": [0.0, 0.008, 0.0]}),
    ("HAT-DEMO-01", "Demo bucket hat (sand)", "headwear", lambda: bucket_hat(), {"pivot": [0.0, 0.0, 0.0]}),
    ("EAR-DEMO-01", "Demo gold hoops", "earrings", lambda: hoop_earring(), {}),
    ("EAR-DEMO-02", "Demo pearl drops (gold)", "earrings", lambda: drop_earring(), {}),
    ("DRS-DEMO-01", "Demo A-line dress (wine)", "clothing", lambda: a_line_dress(), {"options": {"region": "full"}}),
    ("TOP-DEMO-01", "Demo tank top (ecru)", "clothing", lambda: tank_top(), {"options": {"region": "upper"}}),
    ("TOP-DEMO-02", "Demo fitted knit (camel)", "clothing", lambda: fitted_knit(), {"options": {"region": "upper"}, "pivot": [0.0, -0.0727, 0.0]}),
]


def generate(out_dir: str | Path, log=print) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    models = []
    for sku, name, cat, build, overrides in DEMOS:
        parts, mats = build()
        path = out / f"{sku}.glb"
        size = write_glb(path, parts, mats, extras={"tryon": {"sku": sku, "category": cat, "unit": "m", "demo": True}})
        pts = np.concatenate([p["v"] for p in parts])
        cfg, _notes = tracking.suggest_config(cat, pts, units="m")
        if cat == "clothing":
            cfg["pivot"] = [0.0, -0.05, 0.0]              # these garments start at the shoulder tops (y = 0)
        cfg = tracking.validate({**cfg, **{k: {**cfg.get(k, {}), **v} if isinstance(v, dict) else v for k, v in overrides.items()}}, cat)
        tri = int(sum(len(p["f"]) for p in parts))
        models.append({"sku": sku, "name": name, "category": cat, "file": path.name, "bytes": size, "triangles": tri,
                       "bounds_m": {"min": [round(float(x), 4) for x in pts.min(0)], "max": [round(float(x), 4) for x in pts.max(0)]},
                       "tracking": cfg})
        log(f"  {sku:12s} {cat:9s} {tri:6d} triangles  {size / 1024:6.1f} KB")
    old = out / "manifest.json"
    kept = []                                          # the two demo sunglasses are not procedural here: keep their entries
    if old.is_file():
        kept = [m for m in json.loads(old.read_text(encoding="utf-8")).get("models", [])
                if m.get("category") == "sunglasses" and (out / m["file"]).is_file()]
    manifest = {"version": 1, "unit": "m", "generator": "tryon.models3d.demo_categories", "models": kept + models}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest
