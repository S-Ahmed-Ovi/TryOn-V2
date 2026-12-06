"""Make the face fixtures used by tests/js/engine.test.mjs from real photos:

    python tools/make_face_fixtures.py name=path/to/photo.jpg [name2=photo2.png ...]

Each fixture holds the image size, the head pose the server would send (tryon.vision.pose3d.head_pose) and the pixel
positions of a few face-mesh landmarks the tests compare against. The shipped fixtures were made from two public-domain
portraits that come with matplotlib (grace_hopper.jpg) and scikit-image (astronaut.png); the photos themselves are not
part of the project.
"""
import json
import sys
from pathlib import Path

import cv2

from tryon.vision.landmarks import FaceLandmarker
from tryon.vision.pose3d import head_pose

POINTS = (1, 10, 33, 93, 132, 151, 152, 234, 263, 323, 361, 454)
OUT = Path(__file__).resolve().parents[1] / "tests" / "js" / "fixtures"


def main(args: list[str]) -> None:
    fl = FaceLandmarker()
    try:
        for arg in args:
            name, _, path = arg.partition("=")
            img = cv2.imread(path)
            h, w = img.shape[:2]
            face = fl.detect_faces(img)[0]
            pts = {str(i): [round(float(face.landmarks[i][0] * w), 1), round(float(face.landmarks[i][1] * h), 1)] for i in POINTS}
            data = {"source": name, "w": w, "h": h, "pose": head_pose(face.matrix, w, h), "points": pts}
            (OUT / f"face_{name}.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
            print(f"face_{name}.json: yaw {data['pose']['yaw']}, pitch {data['pose']['pitch']}, roll {data['pose']['roll']}")
    finally:
        fl.close()


if __name__ == "__main__":
    main(sys.argv[1:])
