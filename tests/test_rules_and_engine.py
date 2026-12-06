"""Rules and the multi-category recommendation engine (pure Python)."""
import math

import pytest

from tryon.recommend import engine, explain
from tryon.recommend.engine import Item, body_profile, make_profile, recommend, style_of
from tryon.vision.face_shape import SHAPES

M = {"length_cheek": 1.2, "jaw_cheek": 0.8, "fore_jaw": 1.0, "chin_angle": 105}
FRAMES = [Item(f"SUN-{s}", f"{s.title()} sunglasses", "sunglasses", frame_shape=s)
          for s in ("wayfarer", "rectangle", "square", "round", "oval", "cat-eye", "aviator", "geometric")]


def test_rules_cover_every_face_and_frame_shape(rules):
    assert set(rules.face_shapes) == set(SHAPES) == set(engine.SHAPES)
    for face, spec in rules.face_shapes.items():
        assert set(spec["frames"]) == set(rules.frame_shapes), face
        assert set(rules.raw["pairings"][face]) == set(rules.frame_shapes), face


def test_style_tables_cover_every_face_shape():
    for cat, table in engine.STYLE_FIT.items():
        assert set(table) == set(SHAPES), cat
        styles = set(table["oval"])
        assert all(set(t) == styles for t in table.values()), cat
        assert styles <= set(engine.REASONS[cat]), cat
    for shape, table in engine.BODY_FIT.items():
        assert set(table) == set(engine.BODY_FIT["balanced"]), shape


def test_sunglasses_sorted_best_first_and_sane(rules):
    res = recommend(rules, FRAMES, face=make_profile("round", measurements=M, overridden=True), limit=0)
    pcts = [p.percent for p in res]
    assert pcts == sorted(pcts, reverse=True) and all(35 <= p <= 98 for p in pcts)
    assert sum(p.top_pick for p in res) == 6 and all(p.basis == "face" for p in res)


def test_round_faces_prefer_angular_frames(rules):
    res = recommend(rules, FRAMES, face=make_profile("round", overridden=True), limit=0)
    assert res[0].style in {"rectangle", "square", "wayfarer"}
    assert res[-1].style in {"round", "oval"}
    assert res[0].reasons and "round face" in res[0].reasons[0].lower()


def test_style_comes_from_attributes_then_name():
    assert style_of(Item("A", "Summer hat", "headwear", {"style": "Bucket"})) == "bucket"
    assert style_of(Item("B", "Classic Fedora in felt", "headwear")) == "fedora"
    assert style_of(Item("C", "Pearl drop earrings", "earrings")) == "drop"
    assert style_of(Item("D", "Linen wrap dress", "clothing")) == "wrap"
    assert style_of(Item("E", "Mystery", "earrings")) == ""
    assert style_of(Item("F", "Frame", "sunglasses", {"frame_shape": "cat-eye"})) == "cat-eye"


def test_earrings_for_round_faces_favour_length(rules):
    items = [Item("E1", "Gold studs", "earrings"), Item("E2", "Long drop earrings", "earrings"), Item("E3", "Big hoops", "earrings")]
    res = recommend(rules, items, face=make_profile("round", overridden=True))
    assert res[0].sku == "E2" and res[-1].sku in {"E1", "E3"}


def test_hats_for_oblong_faces_favour_wide_brims(rules):
    items = [Item("H1", "Beanie", "headwear"), Item("H2", "Wide brim sun hat", "headwear")]
    assert recommend(rules, items, face=make_profile("oblong", overridden=True))[0].sku == "H2"


def _body(shoulder, hip):
    world = [[0.0, 0.0, 0.0] for _ in range(33)]
    world[11], world[12] = [-shoulder / 2, 0.45, 0], [shoulder / 2, 0.45, 0]
    world[23], world[24] = [-hip / 2, 0.0, 0], [hip / 2, 0.0, 0]
    return {"usable": True, "world": world, "landmarks": []}


def test_body_profile_from_world_landmarks():
    assert body_profile(_body(0.40, 0.22)).shape == "broad-shoulders"
    assert body_profile(_body(0.36, 0.25)).shape == "balanced"
    assert body_profile(_body(0.30, 0.25)).shape == "fuller-hips"
    assert body_profile({"usable": False}) is None and body_profile(None) is None
    assert math.isclose(body_profile(_body(0.40, 0.25)).shoulder_cm, 40.0)


def test_clothing_uses_the_body_and_face_categories_the_face(rules):
    items = [Item("D1", "Bodycon dress", "clothing"), Item("D2", "A-line midi dress", "clothing"), Item("S1", "Square sunglasses", "sunglasses")]
    res = {p.sku: p for p in recommend(rules, items, body=body_profile(_body(0.30, 0.25)), limit=0)}
    assert res["D2"].percent > res["D1"].percent and res["D2"].basis == "body"
    assert res["S1"].basis == "popularity"                     # no face given: neutral, and says so
    assert "Popular" in res["S1"].reasons[0]


def test_also_tried_boosts_and_explains(rules):
    items = [Item("A", "Beanie", "headwear"), Item("B", "Beanie two", "headwear")]
    res = recommend(rules, items, face=make_profile("oval", overridden=True), also_tried={"B": 5})
    assert res[0].sku == "B" and any("also tried" in r for r in res[0].reasons)


def test_current_product_is_excluded_and_limit_applies(rules):
    res = recommend(rules, FRAMES, face=make_profile("oval", overridden=True), exclude={"SUN-round"}, limit=3)
    assert len(res) == 3 and "SUN-round" not in {p.sku for p in res}


def test_override_ignores_probabilities():
    probs = {"oval": 0.9, "round": 0.1}
    p = make_profile("square", probs, M, overridden=True)
    assert p.probabilities["square"] == 1.0 and p.primary == "square"
    blended = make_profile("oval", probs, M)
    assert blended.primary == "oval" and abs(sum(blended.probabilities.values()) - 1) < 1e-9
    with pytest.raises(ValueError):
        make_profile("triangle")


def test_explain_texts():
    assert explain.personal_note("round", M) and explain.proportion_note("balanced")
    assert len(explain.describe_face(M)) == 4
