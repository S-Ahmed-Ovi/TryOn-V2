"""The platform's demo model library (data/demo_models): two sunglasses, a cap, a hat, two pairs of earrings and three
garments, so every category can be tried before a merchant has its own 3D models. See data/demo_models/manifest.json.

They belong to the platform, not to a tenant. A tenant gets its own copy (a row in `assets` and a file in its own
storage folder) when a product is linked to one - automatically by SKU on synchronisation, or by hand in the dashboard.
"""
from __future__ import annotations

import json
from pathlib import Path

CATEGORY_ORDER = ("sunglasses", "headwear", "earrings", "clothing")


class DemoLibrary:
    def __init__(self, settings) -> None:
        self.demo_dir = Path(getattr(settings, "demo_dir", None) or Path(settings.data_dir) / "demo_models")
        self.items: dict[str, dict] = {}
        manifest = self.demo_dir / "manifest.json"
        if manifest.is_file():
            for m in json.loads(manifest.read_text(encoding="utf-8")).get("models", []):
                attrs = m.get("attributes") or {}
                self.items[m["sku"].upper()] = {
                    "sku": m["sku"], "name": m.get("name", m["sku"]), "frame_shape": attrs.get("frame_shape", ""), "file": m["file"],
                    "color": attrs.get("color", ""), "bytes": m.get("bytes", 0), "triangles": m.get("triangles", 0),
                    "frame_width_mm": attrs.get("frame_width_mm"), "audience": attrs.get("audience", ""),
                    "thumb": None, "cutout": None, "category": m["category"], "tracking": m.get("tracking"),
                    "attributes": attrs, "dir": str(self.demo_dir),
                }

    def get(self, sku: str) -> dict | None:
        return self.items.get((sku or "").upper())

    def path(self, sku: str) -> Path | None:
        item = self.get(sku)
        if not item:
            return None
        p = Path(item.get("dir") or self.demo_dir) / item["file"]
        return p if p.is_file() else None

    def listing(self, category: str | None = None) -> list[dict]:
        items = [{k: v for k, v in i.items() if k != "dir"} for i in self.items.values() if not category or i["category"] == category]
        order = {c: n for n, c in enumerate(CATEGORY_ORDER)}
        return sorted(items, key=lambda i: (order.get(i["category"], 9), i["sku"]))
