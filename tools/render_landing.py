"""Compose the landing page's studio shots from the layers tools/render_landing.mjs writes.

    python tools/render_landing.py            # renders every shot into src/tryon/web/static/saas/landing/

Every product in these pictures is placed by its real category adapter on the display bust (tools/make_bust.py); this
script only adds what a photographer's studio would: a backdrop, soft contact shadows under each product, a gentle
light falloff and fine grain, so the renders sit together like one set of photographs.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "tryon" / "web" / "static" / "saas" / "landing"

SUN = {"schema": "tryon.tracking/1", "category": "sunglasses", "anchor": "eyes", "units": "m", "pivot": [0, 0, 0],
       "rotation": [0, 0, 0], "scale": 1, "offset": [0, 0, 0], "occlusion": {"head": True}, "options": {"tilt_deg": 4}}


def tracking(sku: str) -> dict:
    man = json.loads((ROOT / "data" / "demo_models" / "manifest.json").read_text())
    return next(m["tracking"] for m in man["models"] if m["sku"] == sku)


def item(category: str, sku: str) -> dict:
    if category == "sunglasses":
        return {"category": category, "file": f"data/demo_models/{sku}.glb", "tracking": SUN}
    return {"category": category, "file": f"data/demo_models/{sku}.glb", "tracking": tracking(sku)}


def render_layers(scene: dict, work: Path) -> dict:
    (work / "scene.json").write_text(json.dumps(scene))
    subprocess.run(["node", str(ROOT / "tools" / "render_landing.mjs"), str(work / "scene.json"), str(work)], check=True,
                   capture_output=True)
    return json.loads((work / "layers.json").read_text())


def compose(info: dict, backdrop: tuple[int, int, int], shadow: float = 0.42, grain: float = 2.2, falloff: float = 0.16) -> Image.Image:
    W, H = info["w"], info["h"]
    img = Image.new("RGBA", (W, H), (*backdrop, 255))
    # light falloff baked into the backdrop, like a lit seamless paper: brighter behind the head, darker at the edges
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.sqrt(((xx - W * 0.52) / W) ** 2 + ((yy - H * 0.36) / H) ** 2)
    light = 1 + falloff * 0.6 - falloff * np.clip(d / 0.75, 0, 1.4)
    base = (np.array(backdrop, float)[None, None] * light[..., None]).clip(0, 255)
    img = Image.fromarray(np.dstack([base, np.full((H, W), 255.0)]).astype(np.uint8), "RGBA")
    for L in info["layers"]:
        layer = Image.open(L["file"]).convert("RGBA")
        full = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        full.paste(layer, (L["x"], L["y"]))
        a = np.asarray(full)[..., 3].astype(float) / 255
        # contact shadow: products a little tighter and darker, the bust soft and wide on the backdrop
        if L["name"] in ("bust", "form"):
            blur, off, k = W * 0.03, (W * 0.018, W * 0.012), shadow * 0.55
        else:
            blur, off, k = W * 0.006, (W * 0.002, W * 0.006), shadow
        sh = Image.fromarray((a * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(blur))
        sh = sh.transform((W, H), Image.AFFINE, (1, 0, -off[0], 0, 1, -off[1]))
        s = np.asarray(sh).astype(float) / 255 * k
        rgb = np.asarray(img)[..., :3].astype(float) * (1 - s[..., None])
        img = Image.fromarray(np.dstack([rgb, np.full((H, W), 255.0)]).clip(0, 255).astype(np.uint8), "RGBA")
        img.alpha_composite(full)
    arr = np.asarray(img)[..., :3].astype(float)
    rng = np.random.default_rng(7)
    arr += rng.normal(0, grain, arr.shape[:2])[..., None]
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGB")


def shot(name: str, scene: dict, backdrop, **kw) -> Path:
    with tempfile.TemporaryDirectory() as tmp:
        info = render_layers(scene, Path(tmp))
        img = compose(info, backdrop, **kw)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.webp"
    img.save(path, "WEBP", quality=88, method=6)
    print(f"{path.relative_to(ROOT)}  {img.size[0]}x{img.size[1]}  {path.stat().st_size // 1024} KB  {info.get('points') or ''}")
    return path


def main(only: set[str]) -> None:
    """Renders the shots named on the command line; with none, the one the page uses (the dress form fallback)."""
    only = only or {"clothing"}
    BACKDROP = (226, 223, 218)
    hero = {"skin": [0.035, 0.035, 0.038], "roughness": 0.38, "w": 1200, "h": 1500, "yaw": -24, "pitch": -5, "dist": 128, "fov": 27, "lift": 7, "ss": 3}
    look = [item("sunglasses", "SUN-DEMO-01"), item("headwear", "CAP-DEMO-01"), item("earrings", "EAR-DEMO-01")]
    shots = {
        "hero-before": ({**hero, "items": []}, BACKDROP),
        "hero-after": ({**hero, "items": look, "points": {"glasses": [-3.4, 2.9, 5.6], "cap": [-2.0, 13.4, 1.5],
                                                         "earring": [7.6, -3.4, -3.4]}}, BACKDROP),
    }
    card = {"w": 900, "h": 1125, "ss": 3, "skin": hero["skin"], "roughness": hero["roughness"]}
    shots.update({
        "shot-sunglasses": ({**card, "yaw": 16, "pitch": -3, "dist": 74, "fov": 27, "lift": -1.5,
                             "items": [item("sunglasses", "SUN-DEMO-02")]}, BACKDROP),
        "shot-headwear": ({**card, "yaw": 34, "pitch": -4, "dist": 92, "fov": 27, "lift": 1.0,
                           "items": [item("headwear", "HAT-DEMO-01")]}, BACKDROP),
        "shot-earrings": ({**card, "yaw": -60, "pitch": -4, "dist": 52, "fov": 27, "lift": 0.5, "shift": -2.2,
                           "items": [item("earrings", "EAR-DEMO-02")]}, BACKDROP),
        "clothing": ({**card, "yaw": -14, "form": {"shoulder_px": 262, "top_px": 190},
                           "items": [item("clothing", "DRS-DEMO-01")]}, BACKDROP),
    })
    for name, (scene, bg) in shots.items():
        if not only or name in only:
            shot(name, scene, bg)


if __name__ == "__main__":
    main(set(sys.argv[1:]))
