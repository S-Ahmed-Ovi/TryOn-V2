"""3.2 image try-on, unit level: picture checks, placements and the tracking configuration made from them."""
import io
import json
from pathlib import Path

import pytest

from tryon.platform import tracking
from tryon.saas import overlay

ROOT = Path(__file__).resolve().parents[1]


def png(w=300, h=200, transparent=True, mode="RGBA"):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0) if transparent else (250, 250, 250, 255))
    ImageDraw.Draw(im).rectangle((50, 40, w - 50, h - 40), fill=(200, 30, 30, 255))
    b = io.BytesIO()
    im.convert(mode).save(b, "PNG")
    return b.getvalue()


def test_upload_is_cropped_resized_and_stored_as_webp():
    data, w, h = overlay.process_upload(png(3000, 1000))
    assert data[8:12] == b"WEBP" and max(w, h) <= overlay.MAX_SIDE
    assert w / h == pytest.approx((3000 - 100) / (1000 - 80), rel=0.05)          # transparent margin cut off (2 % padding)


@pytest.mark.parametrize("data,words", [(b"", "empty"), (b"nope", "not a picture"), (png(transparent=False), "no transparent"),
                                        (png(mode="RGB"), "no transparent")])
def test_unusable_pictures_say_why(data, words):
    with pytest.raises(overlay.OverlayError, match=words):
        overlay.process_upload(data)


def test_every_default_placement_makes_a_valid_configuration():
    for cat in ("sunglasses", "headwear", "earrings", "clothing"):
        pl = overlay.default_placement(cat)
        assert overlay.validate_placement(cat, pl) == pl
        cfg = overlay.tracking_config(cat, pl, 400, 300)
        assert tracking.validate(cfg, cat) == cfg and cfg["units"] == "cm" and cfg["occlusion"]["head"] is False


def test_clothing_card_puts_the_marked_shoulders_at_the_reference_width():
    pl = {"region": "upper", "left": 0.25, "right": 0.75, "top": 0.1, "bottom": 0.6}
    W = overlay.card_width_cm("clothing", pl, 400, 600)
    assert (pl["right"] - pl["left"]) * W == pytest.approx(36.0)
    lower = overlay.tracking_config("clothing", {**pl, "region": "lower"}, 400, 600)
    assert lower["anchor"] == "hips" and lower["options"]["reference"]["width_m"] == 0.28


def test_the_js_fixture_matches_the_server():
    """tests/js/image.test.mjs draws with these configurations; regenerate with tools/make_image_fixtures.py."""
    fx = json.loads((ROOT / "tests" / "js" / "fixtures" / "image_configs.json").read_text(encoding="utf-8"))
    for cat, f in fx.items():
        assert overlay.tracking_config(cat, f["placement"], f["w"], f["h"]) == f["tracking"], cat
