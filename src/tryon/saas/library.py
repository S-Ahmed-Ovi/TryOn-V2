"""The bundled demo model library: the GLB sunglasses that ship with TryOn (data/models3d + the catalogue).

They belong to the platform, not to a tenant. A tenant gets its own copy (a row in `assets` and a file in its own
storage folder) when a product is linked to one - automatically by SKU on synchronisation, or by hand in the dashboard.
"""
from __future__ import annotations

import json
from pathlib import Path

from tryon.config import Settings


class DemoLibrary:
    def __init__(self, settings: Settings) -> None:
        self.models_dir = Path(settings.models_dir)
        self.items: dict[str, dict] = {}
        manifest = self.models_dir / "manifest.json"
        catalog = Path(settings.catalog_json)
        extra: dict[str, dict] = {}
        if catalog.is_file():
            for p in json.loads(catalog.read_text(encoding="utf-8")).get("products", []):
                extra[p["sku"]] = p
        if manifest.is_file():
            for m in json.loads(manifest.read_text(encoding="utf-8")).get("models", []):
                sku = m["sku"]
                c = extra.get(sku, {})
                self.items[sku.upper()] = {
                    "sku": sku, "name": m.get("name", sku), "frame_shape": m.get("frame_shape", ""), "file": m["file"],
                    "color": m.get("color", {}).get("name", ""), "bytes": m.get("bytes", 0), "triangles": m.get("triangles", 0),
                    "frame_width_mm": m.get("frame_width_mm"), "audience": m.get("audience", ""),
                    "thumb": c.get("thumb"), "cutout": c.get("cutout"),
                }

    def get(self, sku: str) -> dict | None:
        return self.items.get((sku or "").upper())

    def path(self, sku: str) -> Path | None:
        item = self.get(sku)
        if not item:
            return None
        p = self.models_dir / item["file"]
        return p if p.is_file() else None

    def listing(self) -> list[dict]:
        return sorted(self.items.values(), key=lambda i: i["sku"])
