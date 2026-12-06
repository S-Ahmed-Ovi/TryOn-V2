"""Body landmarks for clothing try-on: MediaPipe Pose Landmarker on the server's CPU (photo and live camera).

The model file is NOT bundled (it is ~9 MB and has its own download location): `scripts/fetch_models.py` (run by
install.bat) puts it at src/tryon/assets/models/pose_landmarker_full.task (or _lite / _heavy). Without it, clothing try-on
reports itself as unavailable; nothing is approximated from the face.

JSON sent to the browser (static/engine/adapters/clothing.js reads it):
    {"landmarks": [[x, y, z, visibility] x 33],   x, y normalised to the image (y down), z relative depth
     "world":     [[x, y, z] x 33],               metres, origin between the hips (MediaPipe world landmarks)
     "usable": bool, "reason": str (when not usable)}
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import cv2
import numpy as np

from tryon.config import ASSETS_DIR

MODEL_NAMES = ("pose_landmarker_full.task", "pose_landmarker_heavy.task", "pose_landmarker_lite.task")
SHOULDERS, HIPS = (11, 12), (23, 24)
MIN_VISIBILITY = 0.5


def find_model(models_dir: Path = ASSETS_DIR / "models") -> Path | None:
    for name in MODEL_NAMES:
        p = Path(models_dir) / name
        if p.is_file() and p.stat().st_size > 100_000:
            return p
    return None


def body_json(landmarks, world) -> dict:
    """MediaPipe's landmark lists (objects with x, y, z, visibility) -> the browser format, with a usability verdict."""
    lm = [[round(float(p.x), 5), round(float(p.y), 5), round(float(p.z), 5), round(float(getattr(p, "visibility", 1.0) or 0.0), 3)]
          for p in landmarks]
    wl = [[round(float(p.x), 4), round(float(p.y), 4), round(float(p.z), 4)] for p in world] if world else []
    out = {"landmarks": lm, "world": wl, "usable": True}
    if len(lm) < 33:
        return {**out, "usable": False, "reason": "Step back so your whole upper body is visible."}
    vis = lambda ids: all(lm[i][3] >= MIN_VISIBILITY for i in ids)          # noqa: E731
    if not vis(SHOULDERS):
        return {**out, "usable": False, "reason": "Make sure both shoulders are in view."}
    if not vis(HIPS):
        return {**out, "usable": False, "reason": "Step back so your hips are in view too."}
    width = abs(lm[11][0] - lm[12][0])
    if width < 0.04:
        return {**out, "usable": False, "reason": "Turn to face the camera."}
    return out


class _Base:
    running_mode = "IMAGE"

    def __init__(self, model_path: Path | None = None) -> None:
        path = Path(model_path) if model_path else find_model()
        if path is None or not path.is_file():
            raise FileNotFoundError("Pose model missing. Run: python scripts/fetch_models.py  (needed for clothing try-on)")
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        self._mp = mp
        mode = getattr(vision.RunningMode, self.running_mode)
        self._landmarker = vision.PoseLandmarker.create_from_options(
            vision.PoseLandmarkerOptions(
                base_options=mp_python.BaseOptions(model_asset_path=str(path)),
                running_mode=mode, num_poses=1,
                min_pose_detection_confidence=0.5, min_pose_presence_confidence=0.5, min_tracking_confidence=0.5,
                output_segmentation_masks=False))

    def _image(self, bgr: np.ndarray):
        rgb = np.ascontiguousarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        return self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)

    @staticmethod
    def _first(result) -> dict | None:
        if not result.pose_landmarks:
            return None
        world = result.pose_world_landmarks[0] if getattr(result, "pose_world_landmarks", None) else None
        return body_json(result.pose_landmarks[0], world)

    def close(self) -> None:
        if self._landmarker is not None:
            self._landmarker.close()
            self._landmarker = None


class PoseDetector(_Base):
    """Photos (IMAGE mode). Thread-safe: one graph, one photo at a time."""

    def __init__(self, model_path: Path | None = None) -> None:
        super().__init__(model_path)
        self._lock = threading.Lock()

    def detect(self, bgr: np.ndarray) -> dict | None:
        image = self._image(bgr)
        with self._lock:
            return self._first(self._landmarker.detect(image))


class PoseTracker(_Base):
    """One person's live camera (VIDEO mode). One per connection, like FaceTracker."""
    running_mode = "VIDEO"

    def __init__(self, model_path: Path | None = None) -> None:
        super().__init__(model_path)
        self._last_ms = 0

    def process(self, bgr: np.ndarray) -> dict | None:
        now = int(time.monotonic() * 1000)
        self._last_ms = max(now, self._last_ms + 1)
        return self._first(self._landmarker.detect_for_video(self._image(bgr), self._last_ms))


def process_body_frame(tracker, data: bytes) -> dict:
    """The live wire format of vision.live.process_frame, for bodies:  4-byte frame number + JPEG  ->
    {"seq", "ok", "body": {...}} or {"seq", "ok": false, "reason": "no_body" | "unusable" | "bad_frame"}."""
    from tryon.vision.live import MAX_FRAME_BYTES, MAX_SIDE
    t0 = time.perf_counter()
    if len(data) < 12 or len(data) > MAX_FRAME_BYTES:
        return {"seq": 0, "ok": False, "reason": "bad_frame"}
    seq = int.from_bytes(data[:4], "big")
    bgr = cv2.imdecode(np.frombuffer(data, np.uint8, offset=4), cv2.IMREAD_COLOR)
    if bgr is None or max(bgr.shape[:2]) > MAX_SIDE:
        return {"seq": seq, "ok": False, "reason": "bad_frame"}
    body = tracker.process(bgr)
    if body is None:
        return {"seq": seq, "ok": False, "reason": "no_body"}
    ok = bool(body["usable"])
    return {"seq": seq, "ok": ok, **({} if ok else {"reason": "unusable", "message": body.get("reason", "")}), "body": body,
            "ms": round((time.perf_counter() - t0) * 1000, 1)}
