"""Write tests/js/fixtures/image_configs.json: the tracking configurations saas/overlay.py makes for the default
placements of each category (the JS image try-on test draws cards with them).   python tools/make_image_fixtures.py"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tryon.saas import overlay  # noqa: E402

SIZES = {"sunglasses": (400, 140), "headwear": (400, 260), "earrings": (60, 160), "clothing": (300, 500)}
out = {}
for cat, (w, h) in SIZES.items():
    pl = overlay.default_placement(cat)
    out[cat] = {"w": w, "h": h, "placement": pl, "width_cm": overlay.card_width_cm(cat, pl, w, h),
                "tracking": overlay.tracking_config(cat, pl, w, h)}
(ROOT / "tests" / "js" / "fixtures" / "image_configs.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
print("written")
