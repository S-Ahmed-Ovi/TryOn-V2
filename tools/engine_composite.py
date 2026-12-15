"""Put the layers written by tools/engine_render.mjs on a photo:  python tools/engine_composite.py photo.jpg out-prefix result.png

Erase capsules (clothing) are applied to the garment layers first, like the browser compositor does.
"""
import json
import sys

from PIL import Image, ImageDraw


def main(photo: str, prefix: str, out: str, marks: str = "") -> None:
    base = Image.open(photo).convert("RGBA")
    info = json.load(open(f"{prefix}.json"))
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    for l in info["layers"]:
        layer.alpha_composite(Image.open(l["file"]).convert("RGBA"), (int(l["x"]), int(l["y"])))
    if info.get("erase"):
        mask = Image.new("L", base.size, 255)
        d = ImageDraw.Draw(mask)
        for c in info["erase"]:
            (ax, ay), (bx, by), r = c["a"], c["b"], c["r"]
            d.line([(ax, ay), (bx, by)], fill=0, width=int(2 * r))
            for x, y in ((ax, ay), (bx, by)):
                d.ellipse([x - r, y - r, x + r, y + r], fill=0)
        a = layer.getchannel("A")
        layer.putalpha(Image.composite(a, Image.new("L", base.size, 0), mask))
    base.alpha_composite(layer)
    if marks:
        d = ImageDraw.Draw(base)
        for p in json.loads(marks):
            d.ellipse([p[0] - 3, p[1] - 3, p[0] + 3, p[1] + 3], outline=(255, 0, 0, 255), width=2)
    base.convert("RGB").save(out)


if __name__ == "__main__":
    main(*sys.argv[1:])
