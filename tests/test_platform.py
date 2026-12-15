"""Multi-category core without a database or web server: categories, tracking configuration, asset intake, demo models,
body-landmark JSON. Runs anywhere numpy runs:  pytest tests/test_platform.py  (also with --noconftest)."""
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tryon.models3d import demo_categories
from tryon.platform import assets, categories, tracking
from tryon.vision.body import body_json

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data" / "demo_models"
SUNGLASSES = ROOT / "data" / "demo_models"


# ── categories ────────────────────────────────────────────────────────────
def test_four_categories_with_trackers_and_adapters():
    assert set(categories.CATEGORIES) == {"sunglasses", "headwear", "earrings", "clothing"}
    assert {c.tracker for c in categories.CATEGORIES.values()} == {"face", "pose"}
    assert categories.get("clothing").tracker == "pose"
    assert categories.get("earrings").quality == "estimated"          # ears are not detected; we say so
    assert categories.get("").key == "sunglasses"                     # products from before categories existed
    with pytest.raises(ValueError):
        categories.get("shoes")


@pytest.mark.parametrize("text,key", [("Baseball Caps", "headwear"), ("Women > Dresses", "clothing"), ("Gold hoop earrings", "earrings"),
                                      ("Aviator sunglasses", "sunglasses"), ("Gift cards", None), ("T-Shirts", "clothing")])
def test_guess_category_from_retailer_text(text, key):
    assert categories.guess_from_text(text) == key


# ── tracking configuration ────────────────────────────────────────────────
def test_defaults_validate_for_every_category():
    for key in categories.CATEGORIES:
        cfg = tracking.default_config(key)
        assert tracking.validate(cfg, key) == cfg
        assert cfg["schema"] == "tryon.tracking/1" and cfg["anchor"] == categories.get(key).anchors[0]


def test_validation_rejects_bad_values_with_a_clear_message():
    bad = [
        ({"category": "headwear", "scale": 0}, "scale"),
        ({"category": "headwear", "pivot": [1, 2]}, "pivot"),
        ({"category": "headwear", "units": "furlong"}, "units"),
        ({"category": "headwear", "anchor": "earlobes"}, "anchor"),
        ({"category": "earrings", "options": {"ears": "middle"}}, "ears"),
        ({"category": "clothing", "options": {"region": "feet"}}, "region"),
        ({"category": "headwear", "colour": "red"}, "Unknown field"),
        ({"category": "headwear", "options": {"ears": "both"}}, "Unknown option"),
        ({"category": "headwear", "rotation": [0, float("nan"), 0]}, "rotation"),
        ("not an object", "JSON object"),
    ]
    for raw, word in bad:
        with pytest.raises(tracking.ConfigError, match=word):
            tracking.validate(raw)
    with pytest.raises(tracking.ConfigError, match="product is 'earrings'"):
        tracking.validate({"category": "headwear"}, "earrings")


def test_clothing_region_sets_matching_reference_unless_given():
    lower = tracking.validate({"category": "clothing", "options": {"region": "lower"}})
    assert lower["options"]["reference"] == tracking.REGION_REFERENCE["lower"]
    custom = tracking.validate({"category": "clothing", "options": {"region": "lower", "reference": {"width_m": 0.3}}})
    assert custom["options"]["reference"]["width_m"] == 0.3


@pytest.mark.parametrize("cat,size,unit", [("headwear", 0.2, "m"), ("headwear", 20, "cm"), ("headwear", 200, "mm"),
                                           ("earrings", 0.03, "m"), ("earrings", 30, "mm"), ("clothing", 95, "cm"),
                                           ("sunglasses", 140, "mm"), ("clothing", 950, "mm")])
def test_units_are_guessed_from_plausible_sizes(cat, size, unit):
    assert tracking.guess_units(cat, size) == unit


def test_suggested_pivots_for_the_demo_models():
    cap, _ = demo_categories.baseball_cap()
    pts = np.concatenate([p["v"] for p in cap]) * 1000            # the same cap exported in millimetres
    cfg, notes = tracking.suggest_config("headwear", pts)
    assert cfg["units"] == "mm"
    assert np.allclose(cfg["pivot"], [0, 0, 0], atol=0.004)       # bottom of the band, not the drooping brim
    hoop, _ = demo_categories.hoop_earring()
    cfg, _ = tracking.suggest_config("earrings", np.concatenate([p["v"] for p in hoop]))
    assert cfg["pivot"][1] == pytest.approx(0.0014, abs=1e-4)      # top of the earring
    dress, _ = demo_categories.a_line_dress()
    cfg, notes = tracking.suggest_config("clothing", np.concatenate([p["v"] for p in dress]))
    assert cfg["options"]["region"] == "full" and any("Region" in n for n in notes)


def test_wrong_units_produce_a_warning():
    hoop, _ = demo_categories.hoop_earring()
    pts = np.concatenate([p["v"] for p in hoop]) * 1000
    _cfg, notes = tracking.suggest_config("earrings", pts, units="m")       # forced to metres: a 30 m earring
    assert any("Check the units" in n for n in notes)


def test_apply_matches_the_documented_formula():
    cfg = tracking.validate({"category": "headwear", "units": "cm", "pivot": [0.01, 0.02, -0.03], "rotation": [10, -20, 30],
                             "scale": 1.5, "offset": [0.001, 0.002, 0.003]})
    out = tracking.apply(cfg, np.array([[1.0, 2.0, 3.0], [-4, 5, 6]]))
    # same numbers are asserted on the JavaScript side (tests/js/engine.test.mjs)
    assert np.allclose(out, [[-0.017438672, -0.02669162, 0.086287492], [-0.11216555, -0.039233121, 0.109622643]], atol=1e-8)
    R = tracking.rotation_matrix([0, 90, 0])
    assert np.allclose(R @ [0, 0, 1], [1, 0, 0], atol=1e-9)        # +90 deg about Y turns +z towards +x


# ── asset intake ──────────────────────────────────────────────────────────
def _demo_bytes(sku="CAP-DEMO-01"):
    return (DEMO / f"{sku}.glb").read_bytes()


def test_inspect_reports_geometry_and_bounds():
    rep, pts = assets.inspect(_demo_bytes())
    assert rep.ok and rep.triangles > 1000 and rep.meshes == 4 and pts is not None
    d = rep.as_dict()
    assert d["bounds"]["size"][0] == pytest.approx(0.2, abs=0.01)
    rep, _ = assets.inspect((SUNGLASSES / "SUN-DEMO-01.glb").read_bytes())
    assert rep.ok, rep.errors


def test_inspect_refuses_what_the_renderer_cannot_draw():
    doc, binary = assets.split_glb(_demo_bytes())
    doc["extensionsUsed"] = doc["extensionsRequired"] = ["KHR_draco_mesh_compression"]
    rep, _ = assets.inspect(assets.pack_glb(doc, binary))
    assert not rep.ok and "Draco" in rep.errors[0]
    rep, _ = assets.inspect(b"not a model at all")
    assert not rep.ok and "binary glTF" in rep.errors[0]
    doc, binary = assets.split_glb(_demo_bytes())
    doc["meshes"][0]["primitives"][0]["indices"] = doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"]   # garbage indices
    rep, _ = assets.inspect(assets.pack_glb(doc, binary))
    assert not rep.ok


def _as_gltf(glb: bytes) -> tuple[bytes, bytes]:
    doc, binary = assets.split_glb(glb)
    doc["buffers"] = [{"uri": "model.bin", "byteLength": len(binary)}]
    return json.dumps(doc).encode(), binary


def test_gltf_with_bin_and_zip_become_one_glb():
    gltf, binary = _as_gltf(_demo_bytes("EAR-DEMO-02"))
    glb, fmt = assets.read_upload({"earring.gltf": gltf, "model.bin": binary}, 50 << 20)
    assert fmt == "gltf"
    rep, _ = assets.inspect(glb, fmt)
    assert rep.ok and rep.triangles == assets.inspect(_demo_bytes("EAR-DEMO-02"))[0].triangles
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("export/earring.gltf", gltf)
        z.writestr("export/model.bin", binary)
        z.writestr("__MACOSX/._earring.gltf", b"junk")
    glb2, fmt2 = assets.read_upload({"earring.zip": buf.getvalue()}, 50 << 20)
    assert fmt2 == "gltf" and assets.inspect(glb2)[0].ok


def test_gltf_textures_are_embedded():
    gltf, binary = _as_gltf(_demo_bytes("HAT-DEMO-01"))
    doc = json.loads(gltf)
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
    doc["images"] = [{"uri": "textures/cotton.png"}]
    doc["textures"] = [{"source": 0}]
    glb, _ = assets.read_upload({"hat.gltf": json.dumps(doc).encode(), "model.bin": binary, "textures/cotton.png": png}, 50 << 20)
    out, blob = assets.split_glb(glb)
    img = out["images"][0]
    assert "uri" not in img and img["mimeType"] == "image/png"
    view = out["bufferViews"][img["bufferView"]]
    assert blob[view["byteOffset"]: view["byteOffset"] + view["byteLength"]] == png


def test_gltf_cannot_read_outside_the_upload():
    gltf, binary = _as_gltf(_demo_bytes())
    for uri in ("../../etc/passwd", "/etc/passwd", "http://example.com/x.bin", "C:/secrets.bin"):
        doc = json.loads(gltf)
        doc["buffers"][0]["uri"] = uri
        with pytest.raises(assets.AssetError):
            assets.read_upload({"a.gltf": json.dumps(doc).encode(), "model.bin": binary}, 50 << 20)


def test_missing_resource_and_ambiguous_uploads_are_explained():
    gltf, _ = _as_gltf(_demo_bytes())
    with pytest.raises(assets.AssetError, match="model.bin"):
        assets.read_upload({"a.gltf": gltf}, 50 << 20)
    with pytest.raises(assets.AssetError, match="exactly one"):
        assets.read_upload({"a.glb": _demo_bytes(), "b.glb": _demo_bytes()}, 50 << 20)


def test_zip_limits():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.glb", b"\0" * (3 << 20))
    with pytest.raises(assets.AssetError, match="unpacks to more"):
        assets.read_upload({"x.zip": buf.getvalue()}, 1 << 20)


# ── demo models ───────────────────────────────────────────────────────────
def test_demo_models_manifest_matches_files_and_validates():
    manifest = json.loads((DEMO / "manifest.json").read_text())
    cats = {m["category"] for m in manifest["models"]}
    assert cats == {"sunglasses", "headwear", "earrings", "clothing"}
    for m in manifest["models"]:
        rep, _ = assets.inspect((DEMO / m["file"]).read_bytes())
        assert rep.ok, (m["sku"], rep.errors)
        assert tracking.validate(m["tracking"], m["category"]) == m["tracking"]


# ── body landmarks ────────────────────────────────────────────────────────
def _lm(vis=0.99, x=0.5):
    return SimpleNamespace(x=x, y=0.5, z=0.0, visibility=vis)


def test_body_json_usability():
    pts = [_lm() for _ in range(33)]
    pts[11], pts[12] = _lm(x=0.62), _lm(x=0.38)
    out = body_json(pts, pts)
    assert out["usable"] and len(out["landmarks"]) == 33 and len(out["landmarks"][0]) == 4 and len(out["world"][0]) == 3
    pts[23] = _lm(vis=0.1)
    assert body_json(pts, pts)["usable"] is False and "hips" in body_json(pts, pts)["reason"]
    pts = [_lm() for _ in range(33)]
    assert body_json(pts, None)["reason"].startswith("Turn")        # shoulders on top of each other: side-on


# ── machine-readable contract stays in step with the code ────────────────
def test_json_schemas_accept_the_code_defaults():
    jsonschema = pytest.importorskip("jsonschema")
    docs = ROOT / "docs" / "integration" / "schemas"
    schema = json.loads((docs / "tracking-config.schema.json").read_text())
    v = jsonschema.Draft202012Validator(schema)
    for key in categories.CATEGORIES:
        v.validate(tracking.default_config(key))
    for m in json.loads((DEMO / "manifest.json").read_text())["models"]:
        v.validate(m["tracking"])
    assert not v.is_valid({"category": "earrings", "anchor": "crown"})
    cats = json.loads((docs / "categories.json").read_text())["categories"]
    assert [c["key"] for c in cats] == list(categories.CATEGORIES)
    assert all(c["default_tracking_config"] == tracking.default_config(c["key"]) for c in cats)


def test_useragent_and_rate_limiter_and_widget_settings():
    from tryon.platform import ratelimit, useragent, widget_config
    assert useragent.parse("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit Mobile/15E148 Safari/604.1")["device"] == "mobile"
    assert useragent.parse("Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit Chrome/120 Safari/537.36")["device"] == "tablet"
    ua = useragent.parse("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36 Edg/120.0")
    assert ua == {"device": "desktop", "os": "Windows", "browser": "Edge"}
    t = [0.0]
    rl = ratelimit.RateLimiter({"x": ratelimit.Limit(2, 1.0)}, clock=lambda: t[0])
    assert rl.hit("x", "k") == 0 and rl.hit("x", "k") == 0 and rl.hit("x", "k") > 0
    t[0] += 1.0
    assert rl.hit("x", "k") == 0 and rl.hit("x", "other") == 0
    cfg = widget_config.validate({"button_text": " Try it ", "modal": {"size": "medium"}})
    assert cfg["button_text"] == "Try it" and cfg["modal"]["backdrop_close"] is True
    for bad in ({"modal": {"size": "xl"}}, {"theme": "neon"}, {"camera": {"allow_photo": False, "allow_live": False}},
                {"primary_color": "#12345"}, {"colour": "#123456"}, {"behavior": {"show_prices": "yes"}}):
        with pytest.raises(widget_config.WidgetConfigError):
            widget_config.validate(bad)
