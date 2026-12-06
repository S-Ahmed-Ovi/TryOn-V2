"""The face-analysis result as JSON for the widget (shape, plain-language traits, the points used for 2D placement)."""
from __future__ import annotations

from tryon.recommend import explain
from tryon.recommend.rules import Rules


def face_json(a, rules: Rules) -> dict:
    """`a` is a tryon.vision.face_shape.FaceAnalysis that was not rejected."""
    spec = rules.face_shapes[a.shape]
    best = sorted(spec["frames"].items(), key=lambda kv: -kv[1])
    return {
        "shape": a.shape, "label": spec["label"], "summary": spec["summary"], "principle": spec["principle"],
        "confidence": a.confidence, "needs_confirmation": a.needs_confirmation,
        "probabilities": [{"shape": s, "label": rules.face_shapes[s]["label"], "p": p} for s, p in a.probabilities.items()],
        "traits": explain.describe_face(a.measurements),
        "measurements": a.measurements,
        "guide_points": {k: list(v) for k, v in a.guide_points.items()},
        "face_box": list(a.face_box) if a.face_box else None,
        "best_frames": [rules.frame_shapes[f]["label"] for f, sc in best if sc >= 0.85 and f in rules.frame_shapes],
    }
