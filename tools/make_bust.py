"""Build the display mannequin used for the landing page's renders:  python tools/make_bust.py

A head-and-shoulders bust in MediaPipe's canonical face space (centimetres, +x image right, +y up, +z out of the face),
so the category adapters place glasses, hats and earrings on it exactly like they would on a tracked face.

The head is one continuous surface: MediaPipe's canonical face mesh (the real face shape the tracker uses) wrapped onto
the same skull ellipsoid the hat adapter uses as its hidden head, blended at the edge of the face. Ears, neck and
shoulders are simple sculpted shapes, like a shop-window display bust. Writes src/tryon/web/static/saas/landing/bust.glb.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tryon.models3d.meshutil import hex_linear, vertex_normals
from tryon.models3d.glb import write_glb

OUT = ROOT / "src" / "tryon" / "web" / "static" / "saas" / "landing" / "bust.glb"

SKULL_C = np.array([0.0, 2.6, -6.2])
SKULL_R = np.array([8.3, 11.9, 10.2])     # a little rounder than the hat adapter's hidden head, which stays the reference
HEAD_C = np.array([0.0, 1.0, -3.0])                                        # where the head's rays start


def canonical_face():
    s = (ROOT / "src" / "tryon" / "web" / "static" / "engine" / "reference_head.js").read_text()
    pos = np.array(json.loads(re.search(r"positions:\s*(\[[^\]]*\])", s).group(1)), float).reshape(-1, 3)
    idx = np.array(json.loads(re.search(r"indices:\s*(\[[^\]]*\])", s).group(1)), int).reshape(-1, 3)
    return pos, idx


def ray_mesh(o, dirs, pos, idx):
    """Farthest hit distance of rays o + t*d with the triangle mesh (nan where missed)."""
    a, b, c = pos[idx[:, 0]], pos[idx[:, 1]], pos[idx[:, 2]]
    e1, e2 = b - a, c - a
    out = np.full(len(dirs), np.nan)
    for s in range(0, len(dirs), 1500):
        d = dirs[s:s + 1500, None, :]
        p = np.cross(d, e2[None])
        det = (e1[None] * p).sum(-1)
        ok = np.abs(det) > 1e-9
        inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
        tv = o - a
        u = (tv[None] * p).sum(-1) * inv
        q = np.cross(tv, e1)
        v = (d * q[None]).sum(-1) * inv
        t = (e2[None] * q[None]).sum(-1) * inv
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0)
        t = np.where(hit, t, -np.inf).max(1)
        out[s:s + 1500] = np.where(np.isfinite(t), t, np.nan)
    return out


def ray_ellipsoid(o, dirs, c, r):
    oc = (o - c) / r
    d = dirs / r
    A = (d * d).sum(-1)
    B = 2 * (d * oc).sum(-1)
    C = (oc * oc).sum() - 1
    return (-B + np.sqrt(B * B - 4 * A * C)) / (2 * A)


def grid_faces(nu, nv, closed=True):
    f = []
    for i in range(nu - 1):
        for j in range(nv if closed else nv - 1):
            a, b = i * nv + j, i * nv + (j + 1) % nv
            f += [(a, a + nv, b), (b, a + nv, b + nv)]
    return np.array(f, np.int64)


def head(nu=150, nv=220):
    pos, idx = canonical_face()
    th = np.linspace(0.0, np.pi * 0.97, nu)                       # polar angle from +y
    ph = np.linspace(-np.pi, np.pi, nv, endpoint=False)            # the face (+z) in the middle, the seam at the back
    T, P = np.meshgrid(th, ph, indexing="ij")
    dirs = np.stack([np.sin(T) * np.sin(P), np.cos(T), np.sin(T) * np.cos(P)], -1).reshape(-1, 3)
    re_ = ray_ellipsoid(HEAD_C, dirs, SKULL_C, SKULL_R).reshape(nu, nv)
    rf = ray_mesh(HEAD_C, dirs, pos, idx).reshape(nu, nv)
    from scipy.ndimage import binary_erosion, binary_fill_holes
    blur = lambda a, s: gaussian_filter(np.pad(a, ((0, 0), (nv, nv)), mode="wrap"), s)[:, nv:2 * nv]
    hit = ~np.isnan(rf)
    # the face mesh has open eyes and mouth: close them with a smooth lid at the height of the surrounding face
    holes = binary_fill_holes(hit) & ~hit
    filled = blur(np.where(hit, rf, 0.0), 2.5) / np.maximum(blur(hit.astype(float), 2.5), 1e-3)
    rf = np.where(holes, filled, rf)
    mask = binary_erosion(hit | holes, iterations=3)            # the mesh's outermost ring curls back; leave it out
    blur = lambda a, s: gaussian_filter(np.pad(a, ((0, 0), (nv, nv)), mode="wrap"), s)[:, nv:2 * nv]
    # carry the face's height above the skull out past its outline, fading with distance, so the forehead, temples
    # and jaw run smoothly into the skull instead of leaving the edge of a mask
    delta = np.where(mask, rf - re_, 0.0)
    m = mask.astype(float)
    ext = blur(delta, 9.0 * nv / 220) / np.maximum(blur(m, 9.0 * nv / 220), 1e-3)
    out_d = distance_transform_edt(np.pad(~mask, ((0, 0), (nv, nv)), mode="wrap"))[:, nv:2 * nv]
    fade = np.exp(-out_d / 45.0)
    r = re_ + np.where(mask, delta, ext * fade)
    # smooth the seam and the skull, keep the face's own detail
    inner = distance_transform_edt(np.pad(mask, ((0, 0), (nv, nv)), mode="wrap"))[:, nv:2 * nv]
    k = np.clip(1 - inner / 11.0, 0, 1)
    r = blur(r, 0.8) * (1 - k) + blur(r, 3.2) * k
    far = np.clip(out_d / 12.0, 0, 1)[..., None][..., 0]
    r = r * (1 - far) + blur(r, 7.0) * far                          # the skull, away from the face: smooth as a shell
    for i in range(10):                                             # the pole: every column meets at one point
        a = i / 10
        r[i] = r[i] * a + r[i].mean() * (1 - a)
    # shade from a softer copy: the face mesh is coarse (468 points), so its flat triangles would show in the light
    soft = blur(r, 1.15) * 0.85 + r * 0.15
    v = HEAD_C + dirs * r.reshape(-1, 1)
    vs = HEAD_C + dirs * soft.reshape(-1, 1)
    return v, grid_faces(nu, nv), vs


def ellipsoid(c, rad, nu=24, nv=36, rot_y=0.0):
    th = np.linspace(0, np.pi, nu)
    ph = np.linspace(0, 2 * np.pi, nv, endpoint=False)
    T, P = np.meshgrid(th, ph, indexing="ij")
    p = np.stack([np.sin(T) * np.sin(P) * rad[0], np.cos(T) * rad[1], np.sin(T) * np.cos(P) * rad[2]], -1).reshape(-1, 3)
    cy, sy = np.cos(rot_y), np.sin(rot_y)
    p = p @ np.array([[cy, 0, -sy], [0, 1, 0], [sy, 0, cy]])
    return p + c, grid_faces(nu, nv)


def ear(side, nu=24, nv=36):
    # a flattened shell standing out a little from the skull, lobe ending just above the earring point
    v, f = ellipsoid(np.array([side * 7.85, 0.9, -4.6]), np.array([0.85, 3.0, 1.75]), nu, nv, rot_y=side * 0.25)
    # flare the outer rim slightly so it reads as an ear, not a pebble
    rel = v - np.array([side * 7.85, 0.9, -4.6])
    v[:, 0] += side * 0.35 * np.clip(-rel[:, 2] / 1.75, 0, 1)
    return v, f


def torso(k=128, count=220):
    """Neck into shoulders, superellipse sections: (y, half width, half depth, centre z, squareness)."""
    rings = [(-3.0, 5.6, 5.2, -4.6, 2.0), (-8.0, 5.8, 5.3, -4.4, 2.0), (-10.5, 6.2, 5.6, -4.3, 2.1), (-12.5, 7.8, 6.4, -4.2, 2.2),
             (-14.6, 11.0, 7.4, -4.0, 2.5), (-16.6, 15.0, 8.2, -3.8, 2.8), (-18.6, 17.0, 8.9, -3.6, 2.9),
             (-21.0, 17.8, 9.5, -3.3, 2.7), (-24.5, 17.6, 10.3, -2.9, 2.5), (-29.5, 16.9, 10.7, -2.6, 2.4),
             (-35.5, 15.9, 10.4, -2.7, 2.3), (-41.5, 15.3, 9.9, -3.0, 2.3), (-46.0, 15.2, 9.7, -3.1, 2.3)]
    # resample the profile finely so the silhouette is smooth
    ys = np.array([r[0] for r in rings])
    fine = np.linspace(ys[0], ys[-1], count)
    from scipy.ndimage import gaussian_filter1d
    cols = [gaussian_filter1d(np.interp(-fine, -ys, [r[j] for r in rings]), 6 * count / 220, mode='nearest') for j in range(1, 5)]
    t = np.linspace(0, 2 * np.pi, k, endpoint=False)
    s, c = np.sin(t), np.cos(t)
    out = []
    for y, hw, hd, zc, n in zip(fine, *cols):
        x = hw * np.sign(s) * np.abs(s) ** (2 / n)
        z = zc + hd * np.sign(c) * np.abs(c) ** (2 / n)
        out.append(np.c_[x, np.full(k, y), z])
    v = np.concatenate(out)
    f = grid_faces(len(out), k)
    # close the bottom
    centre = len(v)
    v = np.vstack([v, [[0, fine[-1], cols[3][-1]]]])
    base = (len(out) - 1) * k
    f = np.vstack([f, [(base + (j + 1) % k, base + j, centre) for j in range(k)]])
    return v, f


def lathe(prof, k=96, zc=0.0):
    """Elliptical sections (y, half width, half depth) from top to bottom, closed at both ends."""
    t = np.linspace(0, 2 * np.pi, k, endpoint=False)
    rings = [np.c_[w * np.sin(t), np.full(k, y), zc + d * np.cos(t)] for y, w, d in prof]
    v = np.concatenate(rings)
    f = grid_faces(len(rings), k)
    top, bot = len(v), len(v) + 1
    v = np.vstack([v, [[0, prof[0][0], zc], [0, prof[-1][0], zc]]])
    last = (len(rings) - 1) * k
    f = np.vstack([f, [(top, (j + 1) % k, j) for j in range(k)], [(last + j, last + (j + 1) % k, bot) for j in range(k)]])
    return v, f


def dress_form():
    """A tailor's dress form on a tripod stand, in the clothing adapter's garment frame (metres, origin at the top
    centre of the shoulders, front +z, reference body with shoulder joints 36 cm apart), so it can be placed with the
    very same pose the adapter computes for a dress."""
    from scipy.ndimage import gaussian_filter1d
    body = [(0.0, 0.050, 0.046), (-0.012, 0.085, 0.060), (-0.03, 0.140, 0.075), (-0.06, 0.150, 0.092), (-0.11, 0.152, 0.104),
            (-0.18, 0.146, 0.104), (-0.27, 0.122, 0.086), (-0.35, 0.118, 0.082), (-0.45, 0.150, 0.094), (-0.55, 0.150, 0.092),
            (-0.60, 0.120, 0.070)]
    ys = np.array([b[0] for b in body])
    fine = np.linspace(ys[0], ys[-1], 80)
    prof = list(zip(fine, *[gaussian_filter1d(np.interp(-fine, -ys, [b[j] for b in body]), 2, mode="nearest") for j in (1, 2)]))
    form = lathe(prof, 128)
    neck = lathe([(0.075, 0.030, 0.030), (0.068, 0.040, 0.040), (0.0, 0.042, 0.040)], 48)
    knob = lathe([(0.095, 0.0, 0.0), (0.092, 0.016, 0.016), (0.080, 0.020, 0.020), (0.075, 0.012, 0.012)], 32)
    pole = lathe([(-0.58, 0.012, 0.012), (-1.24, 0.012, 0.012)], 24)
    hub = lathe([(-1.22, 0.018, 0.018), (-1.27, 0.030, 0.030), (-1.28, 0.0, 0.0)], 32)
    legs = []
    for a in (0.0, 2.1, 4.2):
        dx, dz = np.sin(a + 0.4), np.cos(a + 0.4)
        lv, lf = lathe([(0.0, 0.009, 0.009), (-0.26, 0.009, 0.009)], 16)
        # lay the rod down along (dx, -drop, dz)
        L = lv[:, 1].copy()
        side = np.c_[lv[:, 0], np.zeros(len(lv)), lv[:, 2]]
        dirv = np.array([dx, -0.16, dz]) / np.linalg.norm([dx, -0.16, dz])
        pts = np.outer(-L, dirv) + side + [0, -1.255, 0]
        legs.append((pts, lf))
    return [("form", *form, "linen"), ("neck", *neck, "linen"), ("knob", *knob, "wood"), ("pole", *pole, "metal"),
            ("hub", *hub, "metal")] + [(f"leg{i}", v, f, "metal") for i, (v, f) in enumerate(legs)]


def bust(out: Path, nu=150, nv=220, k=128, rings=220, ear_res=(24, 36)):
    parts = []
    hv, hf, hs = head(nu, nv)
    parts.append(("head", hv, hf, hs))
    for side in (-1, 1):
        ev, ef = ear(side, *ear_res)
        parts.append((f"ear_{'l' if side < 0 else 'r'}", ev, ef, ev))
    tv, tf = torso(k, rings)
    parts.append(("torso", tv, tf, tv))
    glb_parts = []
    for name, v, f, vs in parts:
        n = vertex_normals(vs, f)
        if (n * (v - v.mean(0))).sum() < 0:                       # make the normals point outwards
            f = f[:, ::-1].copy()
            n = vertex_normals(vs, f)
        bad = np.linalg.norm(n, axis=1) < 0.5                   # the collapsed pole of the head grid
        n[bad] = [0, 1, 0]
        glb_parts.append({"name": name, "v": v.astype(np.float32), "n": n.astype(np.float32), "f": f, "material": 0})
    mat = {"name": "mannequin", "pbrMetallicRoughness": {"baseColorFactor": [*map(float, hex_linear("#cfc6bb")), 1.0],
                                                         "metallicFactor": 0.0, "roughnessFactor": 0.55}}
    out.parent.mkdir(parents=True, exist_ok=True)
    size = write_glb(out, glb_parts, [mat], extras={"tryon": {"unit": "canonical_cm", "use": "landing renders"}})
    print(f"{out.relative_to(ROOT)}: {sum(len(p['f']) for p in glb_parts)} triangles, {size / 1024:.0f} KB")


def write_dress_form():
    mats = {"linen": ("#d8cfbf", 0.0, 0.92), "wood": ("#5a3d27", 0.0, 0.45), "metal": ("#1c1c1e", 0.7, 0.35)}
    names = list(mats)
    form_parts = []
    for name, v, f, m in dress_form():
        n = vertex_normals(v, f)
        if (n * (v - v.mean(0))).sum() < 0:
            f = f[:, ::-1].copy()
            n = vertex_normals(v, f)
        form_parts.append({"name": name, "v": v.astype(np.float32), "n": n.astype(np.float32), "f": f, "material": names.index(m)})
    form_mats = [{"name": k, "pbrMetallicRoughness": {"baseColorFactor": [*map(float, hex_linear(c)), 1.0], "metallicFactor": mt,
                                                      "roughnessFactor": r}} for k, (c, mt, r) in mats.items()]
    out2 = OUT.parent / "dressform.glb"
    size = write_glb(out2, form_parts, form_mats, extras={"tryon": {"unit": "m", "frame": "garment", "use": "landing renders"}})
    print(f"{out2.relative_to(ROOT)}: {sum(len(p['f']) for p in form_parts)} triangles, {size / 1024:.0f} KB")



def main():
    """The dress form is what the page uses (the clothing fallback). `--bust` also writes the display bust used by
    tools/render_landing.py's studio shots."""
    write_dress_form()
    if "--bust" in sys.argv:
        bust(OUT)
        bust(OUT.parent / "bust-lite.glb", nu=72, nv=104, k=72, rings=70, ear_res=(12, 18))


if __name__ == "__main__":
    main()
