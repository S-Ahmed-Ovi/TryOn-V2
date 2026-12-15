"""Where tenant 3D assets live. Local disk for the prototype; replace LocalStorage with an R2/S3 class of the same
shape (save / read_path / move / delete) to go to the cloud.

    storage/tenants/tenant_001/products/product_001/model.glb          (earrings: model-pair.glb / model-left.glb / model-right.glb)
    storage/tenants/tenant_001/unassigned/asset_0007.glb       (uploaded, not yet linked to a product)
    storage/tenants/tenant_001/brand/logo.png
"""
from __future__ import annotations

import shutil
from pathlib import Path


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    # ── paths ──
    @staticmethod
    def tenant_prefix(tenant_id: int) -> str:
        return f"tenants/tenant_{tenant_id:03d}"

    def product_model_path(self, tenant_id: int, product_id: int, slot: str = "main") -> str:
        """main -> model.glb (as before); other slots (earrings: pair / left / right) -> model-<slot>.glb."""
        name = "model.glb" if slot in ("", "main") else f"model-{slot}.glb"
        return f"{self.tenant_prefix(tenant_id)}/products/product_{product_id:03d}/{name}"

    def product_overlay_path(self, tenant_id: int, product_id: int) -> str:
        """3.2: the product's try-on image (a .webp with a transparent background)."""
        return f"{self.tenant_prefix(tenant_id)}/products/product_{product_id:03d}/tryon-image.webp"

    def unassigned_path(self, tenant_id: int, asset_id: int) -> str:
        return f"{self.tenant_prefix(tenant_id)}/unassigned/asset_{asset_id:04d}.glb"

    def logo_path(self, tenant_id: int, ext: str) -> str:
        return f"{self.tenant_prefix(tenant_id)}/brand/logo{ext}"

    def resolve(self, rel: str) -> Path:
        path = (self.root / rel).resolve()
        if self.root != path and self.root not in path.parents:
            raise ValueError("Path escapes the storage folder.")
        return path

    # ── operations ──
    def save(self, rel: str, data: bytes) -> int:
        path = self.resolve(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return len(data)

    def copy_in(self, rel: str, source: Path) -> int:
        path = self.resolve(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)
        return path.stat().st_size

    def read_path(self, rel: str) -> Path | None:
        path = self.resolve(rel)
        return path if path.is_file() else None

    def move(self, old: str, new: str) -> None:
        src, dst = self.resolve(old), self.resolve(new)
        if src == dst or not src.is_file():
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))

    def delete(self, rel: str) -> None:
        path = self.resolve(rel)
        if path.is_file():
            path.unlink()
