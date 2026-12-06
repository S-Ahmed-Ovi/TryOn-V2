"""Model upload, shared by the dashboard (signed-in merchant) and the integration API (secret key).

    files -> one checked .glb -> stored in the tenant's folder -> (optionally) put on a product slot
Sunglasses keep their original treatment: the importer normalises them into the eyewear convention (centred on the bridge,
metres, facing +z), so they behave exactly like the 24 built-in frames. Other categories are stored as uploaded and placed by
their tracking configuration, which starts from the suggestion made while checking the file.
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from tryon.models3d.importer import ImportError_, import_model
from tryon.platform import assets as asset_intake
from tryon.platform import tracking
from tryon.saas import catalog
from tryon.saas.catalog import CatalogError
from tryon.saas.models import Asset, Product


def ingest(s: Session, tenant_id: int, *, settings, storage, files: dict[str, bytes], category: str, unit: str | None,
           product: Product | None, slot: str | None, name: str = "", sku_hint: str = "") -> Asset:
    if product is not None:
        if product.tenant_id != tenant_id:
            raise CatalogError("Product not found.", 404)
        if category and category != product.category_key:
            raise CatalogError(f"The product is '{product.category_key}', not '{category}'.", 409)
        category = product.category_key
    category = category or "sunglasses"
    if product is not None:
        slot = catalog.check_slot(category, slot or "")
    limit = settings.max_glb_mb * 1024 * 1024
    glb, validation = catalog.inspect_upload(files, category, unit, max(limit, settings.max_asset_upload_mb * 1024 * 1024))
    if len(glb) > limit:
        raise CatalogError(f"The model is larger than {settings.max_glb_mb} MB.", 413)
    first = next(iter(files))
    stem = re.sub(r"[^A-Za-z0-9_-]", "", Path(first).stem)[:60] or "MODEL"
    hint = re.sub(r"[^A-Za-z0-9_.-]", "", sku_hint or (product.sku if product else ""))[:60] or stem
    token = uuid.uuid4().hex
    tmp_in, tmp_out = f"tmp/{token}.in.glb", f"tmp/{token}.glb"
    storage.save(tmp_in, glb)
    try:
        meta = {"original": Path(first).name, "files": sorted(Path(f).name for f in files)[:20], "triangles": validation["report"]["triangles"]}
        if category == "sunglasses":
            try:
                rec = import_model(settings, storage.resolve(tmp_in), sku=hint.upper().replace(".", "-") or "MODEL", name=stem,
                                   frame_shape="rectangle", unit=unit or "m", out_file=storage.resolve(tmp_out), update_manifest=False)
            except ImportError_ as exc:
                raise CatalogError(str(exc)) from exc
            except Exception as exc:  # noqa: BLE001 - a malformed file must not become a 500
                raise CatalogError(f"Could not read this model: {exc}") from exc
            meta.update(frame_width_mm=rec["frame_width_mm"], unit=unit or "m")
            validation["suggested_config"] = tracking.default_config("sunglasses")
            validation["notes"] = ["Normalised to the eyewear convention (centre of the bridge, metres, facing +z)."]
        else:
            storage.move(tmp_in, tmp_out)
            meta["unit"] = validation["suggested_config"]["units"]
        asset = Asset(tenant_id=tenant_id, product_id=None, asset_type="glb", name=(name or stem)[:255], sku_hint=hint,
                      source="upload", storage_path="pending", status="ready", meta=meta, category_key=category,
                      slot=slot or "main", format=validation["format"], validation=validation)
        s.add(asset)
        s.flush()
        path = storage.unassigned_path(tenant_id, asset.id)
        asset.size_bytes = storage.resolve(tmp_out).stat().st_size
        storage.move(tmp_out, path)
        asset.storage_path = path
        asset.file_url = f"/api/v1/dashboard/assets/{asset.id}/file"
        if product is not None:
            catalog.assign(s, tenant_id, asset, product, slot or "", storage)
        return asset
    finally:
        storage.delete(tmp_in)
        storage.delete(tmp_out)


def read_files(uploads, limit: int) -> dict[str, bytes]:
    """FastAPI UploadFiles -> {name: bytes}. Refuses more than `limit` bytes in total (read in bounded chunks)."""
    out: dict[str, bytes] = {}
    total = 0
    for f in uploads:
        if f is None:
            continue
        rel = (f.filename or "model.glb").replace("\\", "/").lstrip("/")
        name = rel if ("/" in rel and ".." not in rel.split("/")) else Path(rel).name
        data = f.file.read(limit - total + 1)
        total += len(data)
        if total > limit:
            raise CatalogError(f"The upload is larger than {limit // (1024 * 1024)} MB.", 413)
        out[name] = data
    if len(out) > asset_intake.MAX_ZIP_FILES:
        raise CatalogError("Too many files in one upload.")
    return out


def asset_ids_on(s: Session, tenant_id: int, product_id: int) -> list[int]:
    return list(s.scalars(select(Asset.id).where(Asset.tenant_id == tenant_id, Asset.product_id == product_id)))


__all__ = ["ingest", "read_files", "asset_intake"]
