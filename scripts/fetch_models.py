"""Download the MediaPipe Pose Landmarker model used for clothing try-on (body tracking).

    python scripts/fetch_models.py            # the "full" model (~9 MB), recommended
    python scripts/fetch_models.py lite       # smaller and faster, less precise
    python scripts/fetch_models.py heavy      # most precise, slowest (~30 MB)

The face model ships with TryOn; the pose model does not, because it is large and has its own download location.
Without it everything works except clothing, which is reported as unavailable (reason "tracker_unavailable").
The model is Google's MediaPipe Pose Landmarker; see its model card for licence terms before production use.
"""
from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

DEST = Path(__file__).resolve().parents[1] / "src" / "tryon" / "assets" / "models"
SOURCES = {    # first the address Google's documentation lists today, then the older Google Cloud Storage address
    "lite": ["https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Lite/resolve/main/pose_landmarker_lite.task",
             "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"],
    "full": ["https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Full/resolve/main/pose_landmarker_full.task",
             "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/latest/pose_landmarker_full.task"],
    "heavy": ["https://huggingface.co/litert-community/MediaPipe-PoseLandmarker-Heavy/resolve/main/pose_landmarker_heavy.task",
              "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/latest/pose_landmarker_heavy.task"],
}


def fetch(variant: str = "full") -> Path:
    name = f"pose_landmarker_{variant}.task"
    target = DEST / name
    if target.is_file() and target.stat().st_size > 1_000_000:
        print(f"{name} is already installed ({target.stat().st_size / 1e6:.1f} MB).")
        return target
    DEST.mkdir(parents=True, exist_ok=True)
    last = None
    for url in SOURCES[variant]:
        try:
            print(f"Downloading {url} ...")
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "TryOn-setup"}), timeout=120) as r:
                data = r.read(80 * 1024 * 1024)
            if len(data) < 1_000_000 or data[:2] != b"PK":           # a .task file is a zip archive
                raise ValueError(f"unexpected download ({len(data)} bytes)")
            tmp = target.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(target)
            print(f"Saved {target} ({len(data) / 1e6:.1f} MB, sha256 {hashlib.sha256(data).hexdigest()[:16]}...).")
            return target
        except Exception as exc:  # noqa: BLE001 - try the next mirror, report at the end
            last = exc
            print(f"  failed: {exc}")
    raise SystemExit(f"Could not download the pose model ({last}). Download it by hand from the MediaPipe Pose Landmarker page "
                     f"and save it as {target}.")


if __name__ == "__main__":
    variant = (sys.argv[1] if len(sys.argv) > 1 else "full").lower()
    if variant not in SOURCES:
        raise SystemExit(f"Choose one of: {', '.join(SOURCES)}")
    fetch(variant)
