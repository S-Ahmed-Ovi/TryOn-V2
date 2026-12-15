"""Make the landing page's photo try ons from a real portrait:  python tools/render_landing_photo.py portrait.jpg

The portrait goes through the same pipeline as a shopper's photo: MediaPipe face tracking (tryon.vision), then each
product is placed by its category adapter (tools/engine_render.mjs) and laid on the photo. Nothing is positioned by hand.
Only use a portrait you have the rights to: the person's own photo, or one licensed for this use.

Writes into src/tryon/web/static/saas/landing/:
    python tools/render_landing_photo.py --body fullbody.jpg     # the clothing card (needs the pose model: fetch_models)
    The page's clothing card is 900x1125; if the new picture has another size, update its width/height in landing.html.

    photo-before.webp, photo-after.webp      the hero comparison (sunglasses + cap + earrings)
    photo-sunglasses.webp, photo-headwear.webp, photo-earrings.webp   one product each, for the category cards
    photo.json                                where each product sits in the hero picture (for the callouts)
    photo-live.webp, photo-live.json          the whole portrait and its head pose, for the live preview
    clothing.webp                             with --body: the full length photo wearing the demo dress (the page's
                                              clothing card; without it the card shows the dress form render)
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
from render_landing import item

from tryon.vision.landmarks import FaceLandmarker
from tryon.vision.pose3d import head_pose

OUT = ROOT / "src" / "tryon" / "web" / "static" / "saas" / "landing"
UPSCALE = 1280                     # render the products at this size so they stay crisp on high density screens


def track(img: np.ndarray) -> dict:
    h, w = img.shape[:2]
    fl = FaceLandmarker()
    try:
        faces = fl.detect_faces(img)
    finally:
        fl.close()
    if not faces:
        sys.exit("No face found in the portrait.")
    face = faces[0]
    pts = np.array([[p[0] * w, p[1] * h] for p in face.landmarks])
    return {"w": w, "h": h, "pose": head_pose(face.matrix, w, h), "face_box": [*pts.min(0).tolist(), *pts.max(0).tolist()]}


def layers(tracking: dict, it: dict, work: Path, name: str) -> list[dict]:
    tf, cf = work / f"{name}-tracking.json", work / f"{name}-config.json"
    tf.write_text(json.dumps(tracking))
    cf.write_text(json.dumps(it["tracking"]))
    subprocess.run(["node", str(ROOT / "tools" / "engine_render.mjs"), it["category"], str(ROOT / it["file"]), str(tf), str(cf),
                    str(work / name)], check=True, capture_output=True)
    return json.loads((work / f"{name}.json").read_text())["layers"]


def compose(photo: Image.Image, items: list[list[dict]]) -> tuple[Image.Image, dict]:
    base = photo.convert("RGBA")
    W, H = base.size
    boxes = {}
    for cat, ls in items:
        full = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for L in ls:
            full.alpha_composite(Image.open(L["file"]).convert("RGBA"), (int(L["x"]), int(L["y"])))
        a = np.asarray(full)[..., 3]
        ys, xs = np.nonzero(a > 40)
        if len(xs):
            boxes[cat] = [float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())]
        # a soft contact shadow, as the widget's compositor draws
        sh = Image.fromarray(a).filter(ImageFilter.GaussianBlur(W * 0.008)).transform((W, H), Image.AFFINE, (1, 0, 0, 0, 1, -W * 0.005))
        dark = Image.new("RGBA", (W, H), (8, 10, 9, 0))
        dark.putalpha(sh.point(lambda v: int(v * 0.32)))
        base.alpha_composite(dark)
        base.alpha_composite(full)
    return base.convert("RGB"), boxes


def crop_45(img: Image.Image, cx: float, top: float, width: float) -> tuple[Image.Image, tuple[int, int]]:
    """A 4:5 crop `width` pixels wide (as far as the photo allows), centred on cx, starting at `top`."""
    W, H = img.size
    cw = int(min(W, H * 4 / 5, width))
    x0 = int(min(max(cx - cw / 2, 0), W - cw))
    y0 = int(min(max(top, 0), H - int(cw * 5 / 4))) if cw * 5 / 4 < H else 0
    ch = min(H - y0, int(cw * 5 / 4))
    return img.crop((x0, y0, x0 + cw, y0 + ch)), (x0, y0)


def pad_top(img: Image.Image, frac: float = 0.16) -> Image.Image:
    """Room above the head for a hat: extend a plain studio backdrop upwards by repeating its top rows, softened.
    Only for portraits shot on a seamless background; the person is untouched."""
    a = np.asarray(img)
    n = int(img.height * frac)
    strip = np.repeat(a[:6].mean(0, keepdims=True), n, 0).astype(np.uint8)
    strip = cv2.GaussianBlur(strip, (0, 0), 6)
    noise = np.random.default_rng(3).normal(0, 1.2, strip.shape[:2])[..., None]
    out = np.concatenate([(strip + noise).clip(0, 255).astype(np.uint8), a]).astype(np.float32)
    # blend the seam over a wide band, background only (rows above the hair are plain backdrop)
    k = min(120, int(img.height * 0.04))
    for i in range(k):
        t = (i / k) ** 1.5
        out[n + i] = out[n + i] * t + strip[-1].astype(np.float32) * (1 - t)
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def main(path: str) -> None:
    src = pad_top(Image.open(path).convert("RGB"))
    k = UPSCALE / max(src.size)
    photo = src.resize((round(src.width * k), round(src.height * k)), Image.LANCZOS) if k > 1 else src
    tracking = track(cv2.cvtColor(np.asarray(photo), cv2.COLOR_RGB2BGR))
    fb = tracking["face_box"]
    cx = (fb[0] + fb[2]) / 2
    fw, fh = fb[2] - fb[0], fb[3] - fb[1]
    frame = {"cx": cx, "top": fb[1] - 0.95 * fh, "width": fw * 3.3}      # head and shoulders, room for a hat
    looks = {
        "photo-after": [("sunglasses", item("sunglasses", "SUN-DEMO-01")), ("headwear", item("headwear", "CAP-DEMO-01")),
                        ("earrings", item("earrings", "EAR-DEMO-01"))],
        "photo-sunglasses": [("sunglasses", item("sunglasses", "SUN-DEMO-02"))],
        "photo-headwear": [("headwear", item("headwear", "HAT-DEMO-01"))],
        "photo-earrings": [("earrings", item("earrings", "EAR-DEMO-02"))],
    }
    OUT.mkdir(parents=True, exist_ok=True)
    info = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        before, off = crop_45(photo, frame["cx"], frame["top"], frame["width"])
        before.save(OUT / "photo-before.webp", "WEBP", quality=88, method=6)
        for name, its in looks.items():
            rendered = [(cat, layers(tracking, it, work, f"{name}-{cat}")) for cat, it in its]
            img, boxes = compose(photo, rendered)
            zoom = {"photo-sunglasses": 0.78, "photo-earrings": 0.62}.get(name, 1.0)   # closer crops for the small products
            out, off = crop_45(img, frame["cx"], frame["top"] + fh * (1 - zoom) * 1.6, frame["width"] * zoom)
            out.save(OUT / f"{name}.webp", "WEBP", quality=88, method=6)
            if name == "photo-after":
                cw, ch = out.size
                info = {cat: {"x": round(((b[0] + b[2]) / 2 - off[0]) / cw, 4), "y": round(((b[1] + b[3]) / 2 - off[1]) / ch, 4),
                              "box": [round((b[0] - off[0]) / cw, 4), round((b[1] - off[1]) / ch, 4), round((b[2] - off[0]) / cw, 4),
                                      round((b[3] - off[1]) / ch, 4)]} for cat, b in boxes.items()}
            print(f"{name}.webp  {out.size[0]}x{out.size[1]}")
    # the live preview: the whole portrait and its tracking result; the browser places products on it with the adapters
    k = 900 / photo.width
    photo.resize((900, round(photo.height * k)), Image.LANCZOS).save(OUT / "photo-live.webp", "WEBP", quality=86, method=6)
    cw = min(frame["width"] * 0.9, photo.width)                    # what the preview shows: head and shoulders, 4:5
    cx0 = min(max(frame["cx"] - cw / 2, 0), photo.width - cw)
    cy0 = max(frame["top"], 0)
    crop = [round(v * k, 1) for v in (cx0, cy0, cw, cw * 5 / 4)]
    (OUT / "photo-live.json").write_text(json.dumps({"w": 900, "h": round(photo.height * k), "crop": crop, "pose": tracking["pose"]}))
    (OUT / "photo.json").write_text(json.dumps({"pose": {k: tracking["pose"][k] for k in ("yaw", "pitch", "roll")}, "products": info}, indent=1))
    print(json.dumps(info))


def main_body(path: str) -> None:
    """Clothing on a full length photo: MediaPipe Pose (scripts/fetch_models.py downloads the model), then the clothing
    adapter, exactly like the widget's photo mode."""
    from tryon.vision.body import PoseDetector, find_model
    if find_model() is None:
        sys.exit("The body tracking model isn't installed. Run scripts/fetch_models.py (or fetch_models.bat) first.")
    photo = Image.open(path).convert("RGB")
    bgr = cv2.cvtColor(np.asarray(photo), cv2.COLOR_RGB2BGR)
    det = PoseDetector()
    try:
        body = det.detect(bgr)
    finally:
        det.close()
    if not body or not body.get("usable"):
        sys.exit(f"No usable body found: {(body or {}).get('reason', 'no person detected')}")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        ls = layers({"w": photo.width, "h": photo.height, "tracking": {"body": body}}, item("clothing", "DRS-DEMO-01"), work, "dress")
        img, _ = compose(photo, [("clothing", ls)])
    lm = body["landmarks"]
    cx = (lm[11][0] + lm[12][0]) / 2 * photo.width
    top = min(lm[0][1], lm[11][1]) * photo.height - 0.12 * photo.height
    out, _ = crop_45(img, cx, top, photo.width * 0.62)
    out.save(OUT / "clothing.webp", "WEBP", quality=88, method=6)   # replaces the dress form picture on the page
    print(f"clothing.webp  {out.size[0]}x{out.size[1]}")


if __name__ == "__main__":
    if sys.argv[1] == "--body":
        main_body(sys.argv[2])
    else:
        main(sys.argv[1])
