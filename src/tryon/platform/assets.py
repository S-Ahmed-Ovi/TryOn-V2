"""3D asset intake: read what a merchant uploads (.glb, or .gltf with its .bin and textures, or a .zip of those), check it
against what the browser renderer can draw, and turn it into one self-contained .glb.

Nothing here changes the model's geometry. Placement is a separate tracking configuration (tracking.py), so a model with
an unusual origin, axis or unit is kept as it is and placed by configuration.
"""
from __future__ import annotations

import base64
import io
import json
import posixpath
import struct
import zipfile
from dataclasses import dataclass, field

import numpy as np

from tryon.models3d.glb import read_accessor

GLB_MAGIC = 0x46546C67
JSON_CHUNK, BIN_CHUNK = 0x4E4F534A, 0x004E4942
IMAGE_TYPES = {"image/png", "image/jpeg", "image/webp"}
UNSUPPORTED_EXTENSIONS = {
    "KHR_draco_mesh_compression": "Draco compression",
    "EXT_meshopt_compression": "meshopt compression",
    "KHR_texture_basisu": "Basis/KTX2 textures",
    "KHR_mesh_quantization": "quantized vertex data",
}
IGNORED_EXTENSIONS = {"KHR_materials_emissive_strength", "KHR_texture_transform", "KHR_materials_specular", "KHR_materials_ior",
                      "KHR_materials_transmission", "KHR_materials_clearcoat", "KHR_materials_sheen", "KHR_lights_punctual",
                      "KHR_materials_unlit", "KHR_materials_volume", "KHR_materials_variants"}
MAX_TRIANGLES = 300_000
WARN_TRIANGLES = 80_000
MAX_ZIP_FILES = 200


class AssetError(ValueError):
    """The upload cannot be used. The message tells the merchant what to change."""


@dataclass
class Report:
    ok: bool
    format: str
    meshes: int = 0
    primitives: int = 0
    vertices: int = 0
    triangles: int = 0
    materials: int = 0
    textures: int = 0
    has_normals: bool = True
    has_uvs: bool = False
    bounds_min: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    bounds_max: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    extensions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        size = [round(b - a, 6) for a, b in zip(self.bounds_min, self.bounds_max)]
        return {"ok": self.ok, "format": self.format, "meshes": self.meshes, "primitives": self.primitives, "vertices": self.vertices,
                "triangles": self.triangles, "materials": self.materials, "textures": self.textures, "has_normals": self.has_normals,
                "has_uvs": self.has_uvs, "bounds": {"min": self.bounds_min, "max": self.bounds_max, "size": size},
                "extensions": self.extensions, "errors": self.errors, "warnings": self.warnings}


# ── GLB container ─────────────────────────────────────────────────────────
def split_glb(data: bytes) -> tuple[dict, bytes]:
    if len(data) < 20 or struct.unpack_from("<I", data, 0)[0] != GLB_MAGIC:
        raise AssetError("This is not a binary glTF (.glb) file.")
    version, total = struct.unpack_from("<II", data, 4)
    if version != 2:
        raise AssetError(f"Only glTF 2.0 is supported (this file is version {version}).")
    if total > len(data):
        raise AssetError("The .glb file is truncated.")
    pos, doc, binary = 12, None, b""
    while pos + 8 <= total:
        length, kind = struct.unpack_from("<II", data, pos)
        chunk = data[pos + 8: pos + 8 + length]
        if len(chunk) != length:
            raise AssetError("The .glb file is truncated.")
        if kind == JSON_CHUNK and doc is None:
            try:
                doc = json.loads(chunk.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise AssetError("The .glb file's JSON part is damaged.") from exc
        elif kind == BIN_CHUNK and not binary:
            binary = bytes(chunk)
        pos += 8 + length
    if not isinstance(doc, dict):
        raise AssetError("The .glb file has no glTF JSON.")
    return doc, binary


def pack_glb(doc: dict, binary: bytes) -> bytes:
    js = bytearray(json.dumps(doc, separators=(",", ":")).encode("utf-8"))
    while len(js) % 4:
        js.append(0x20)
    blob = bytearray(binary)
    while len(blob) % 4:
        blob.append(0)
    total = 12 + 8 + len(js) + (8 + len(blob) if blob else 0)
    out = bytearray(struct.pack("<III", GLB_MAGIC, 2, total))
    out += struct.pack("<II", len(js), JSON_CHUNK) + js
    if blob:
        out += struct.pack("<II", len(blob), BIN_CHUNK) + blob
    return bytes(out)


# ── .gltf + resources -> .glb ─────────────────────────────────────────────
def _data_uri(uri: str) -> bytes | None:
    if not uri.startswith("data:"):
        return None
    head, _, payload = uri.partition(",")
    if ";base64" not in head:
        raise AssetError("Only base64 data URIs are supported in .gltf files.")
    try:
        return base64.b64decode(payload, validate=False)
    except ValueError as exc:
        raise AssetError("A data URI in the .gltf file is not valid base64.") from exc


def _safe_name(uri: str) -> str:
    """A relative resource name inside the upload. Absolute paths, URLs and '..' are refused (no reading outside the upload)."""
    from urllib.parse import unquote
    name = unquote(uri).replace("\\", "/")
    if "://" in name or name.startswith("/") or ":" in name.split("/")[0]:
        raise AssetError(f"The .gltf refers to '{uri}', which is not a file of the upload. Use relative file names.")
    norm = posixpath.normpath(name)
    if norm.startswith("..") or norm.startswith("/"):
        raise AssetError(f"The .gltf refers to '{uri}' outside of the upload.")
    return norm


def gltf_to_glb(gltf: bytes, resources: dict[str, bytes]) -> bytes:
    """A .gltf JSON document plus the files it names (buffers, images) -> one .glb with everything embedded."""
    try:
        doc = json.loads(gltf.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AssetError("The .gltf file is not valid JSON.") from exc
    if not isinstance(doc, dict) or str(doc.get("asset", {}).get("version", "")).split(".")[0] != "2":
        raise AssetError("Only glTF 2.0 files are supported.")
    lookup = {posixpath.normpath(k.replace("\\", "/")): v for k, v in resources.items()}
    lookup_base = {posixpath.basename(k): v for k, v in lookup.items()}

    def fetch(uri: str) -> bytes:
        inline = _data_uri(uri)
        if inline is not None:
            return inline
        name = _safe_name(uri)
        if name in lookup:
            return lookup[name]
        if posixpath.basename(name) in lookup_base:
            return lookup_base[posixpath.basename(name)]
        raise AssetError(f"The .gltf needs '{name}', which was not uploaded. Upload it together with the .gltf (or as one .zip).")

    blob = bytearray()
    old_buffers = doc.get("buffers", [])
    starts = []
    for buf in old_buffers:
        if "uri" not in buf:
            raise AssetError("A buffer in the .gltf has no 'uri'.")
        data = fetch(buf["uri"])
        if len(data) < buf.get("byteLength", 0):
            raise AssetError(f"Buffer '{buf.get('uri', '')[:40]}' is shorter than the .gltf says.")
        while len(blob) % 8:
            blob.append(0)
        starts.append(len(blob))
        blob.extend(data[: buf.get("byteLength", len(data))])
    for view in doc.get("bufferViews", []):
        b = view.get("buffer", 0)
        if not 0 <= b < len(starts):
            raise AssetError("A bufferView points at a buffer that does not exist.")
        view["buffer"] = 0
        view["byteOffset"] = view.get("byteOffset", 0) + starts[b]
    views = doc.setdefault("bufferViews", [])
    for img in doc.get("images", []):
        if "uri" in img:
            data = fetch(img["uri"])
            mime = img.get("mimeType") or _sniff_image(data)
            while len(blob) % 4:
                blob.append(0)
            views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
            blob.extend(data)
            img.pop("uri")
            img["bufferView"] = len(views) - 1
            img["mimeType"] = mime
    doc["buffers"] = [{"byteLength": len(blob)}] if blob else []
    return pack_glb(doc, bytes(blob))


def _sniff_image(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


def read_upload(files: dict[str, bytes], max_total: int) -> tuple[bytes, str]:
    """The uploaded files (name -> bytes) -> (glb bytes, original format). Accepts one .glb, one .gltf with its resources,
    or one .zip containing either. Zip archives are read with limits (file count, total size) so they cannot explode."""
    if not files:
        raise AssetError("No file was uploaded.")
    names = {posixpath.basename(n.replace("\\", "/")): n for n in files}
    zips = [n for n in names if n.lower().endswith(".zip")]
    if zips:
        if len(files) != 1:
            raise AssetError("Upload the .zip on its own.")
        files = _unzip(files[names[zips[0]]], max_total)
        names = {posixpath.basename(n): n for n in files}
    glbs = [n for n in names if n.lower().endswith(".glb")]
    gltfs = [n for n in names if n.lower().endswith(".gltf")]
    if len(glbs) + len(gltfs) != 1:
        raise AssetError("Upload exactly one .glb or one .gltf (with its .bin and texture files), or a .zip with them.")
    if glbs:
        return files[names[glbs[0]]], "glb"
    main = names[gltfs[0]]
    others = {k: v for k, v in files.items() if k != main}
    return gltf_to_glb(files[main], others), "gltf"


def _unzip(data: bytes, max_total: int) -> dict[str, bytes]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise AssetError("The .zip file is damaged.") from exc
    infos = [i for i in zf.infolist() if not i.is_dir() and not posixpath.basename(i.filename).startswith(".")
             and "__MACOSX" not in i.filename]
    if len(infos) > MAX_ZIP_FILES:
        raise AssetError(f"The .zip contains more than {MAX_ZIP_FILES} files.")
    if sum(i.file_size for i in infos) > max_total:
        raise AssetError(f"The .zip unpacks to more than {max_total // (1024 * 1024)} MB.")
    out = {}
    for i in infos:
        with zf.open(i) as fh:
            chunk = fh.read(max_total + 1)
        if len(chunk) > max_total:
            raise AssetError("A file in the .zip is too large.")
        out[i.filename] = chunk
    return out


# ── inspection ─────────────────────────────────────────────────────────────
def _local_matrix(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], float).reshape(4, 4).T
    x, y, z, w = node.get("rotation", [0, 0, 0, 1])
    sx, sy, sz = node.get("scale", [1, 1, 1])
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4)
    M[:3, :3] = R * [sx, sy, sz]
    M[:3, 3] = node.get("translation", [0, 0, 0])
    return M


def scene_points(doc: dict, binary: bytes, limit: int = 2_000_000) -> np.ndarray:
    """Every vertex of the default scene with node transforms applied (file units)."""
    pts: list[np.ndarray] = []
    count = 0
    seen: set[int] = set()

    def visit(i: int, parent: np.ndarray, depth: int) -> None:
        nonlocal count
        if depth > 64 or i in seen or not 0 <= i < len(doc.get("nodes", [])):
            raise AssetError("The node hierarchy of the model is invalid (cycle or missing node).")
        seen.add(i)
        node = doc["nodes"][i]
        world = parent @ _local_matrix(node)
        if "mesh" in node:
            for prim in doc["meshes"][node["mesh"]]["primitives"]:
                if prim.get("mode", 4) != 4 or "POSITION" not in prim.get("attributes", {}):
                    continue
                p = read_accessor(doc, binary, prim["attributes"]["POSITION"]).astype(float).reshape(-1, 3)
                count += len(p)
                if count > limit:
                    raise AssetError("The model has too many vertices.")
                pts.append(p @ world[:3, :3].T + world[:3, 3])
        for c in node.get("children", []):
            visit(c, world, depth + 1)
        seen.discard(i)

    scenes = doc.get("scenes") or [{"nodes": list(range(len(doc.get("nodes", []))))}]
    scene = scenes[doc.get("scene", 0)] if 0 <= doc.get("scene", 0) < len(scenes) else scenes[0]
    for n in scene.get("nodes", []):
        visit(n, np.eye(4), 0)
    if not pts:
        raise AssetError("The model has no triangle meshes.")
    return np.concatenate(pts)


def inspect(glb: bytes, fmt: str = "glb") -> tuple[Report, np.ndarray | None]:
    """Check a .glb against what TryOn can render. Returns (report, points in file units or None when unreadable)."""
    rep = Report(ok=False, format=fmt)
    try:
        doc, binary = split_glb(glb)
    except AssetError as exc:
        rep.errors.append(str(exc))
        return rep, None
    used = sorted(set(doc.get("extensionsUsed", [])) | set(doc.get("extensionsRequired", [])))
    rep.extensions = used
    for ext in used:
        if ext in UNSUPPORTED_EXTENSIONS:
            rep.errors.append(f"{UNSUPPORTED_EXTENSIONS[ext]} ({ext}) is not supported. Export the model without it.")
        elif ext not in IGNORED_EXTENSIONS:
            (rep.errors if ext in doc.get("extensionsRequired", []) else rep.warnings).append(
                f"The extension {ext} is not supported and will be ignored.")
    for ext in used:
        if ext in IGNORED_EXTENSIONS:
            rep.warnings.append(f"{ext} is ignored by the renderer (the model still works).")
    for buf in doc.get("buffers", []):
        if "uri" in buf:
            rep.errors.append("The .glb refers to an external buffer file. Export a self-contained .glb, or upload the .gltf with its files.")
    if rep.errors:
        return rep, None
    try:
        meshes = doc.get("meshes", [])
        rep.meshes = len(meshes)
        rep.materials = len(doc.get("materials", []))
        rep.textures = len(doc.get("textures", []))
        for m in meshes:
            for prim in m.get("primitives", []):
                rep.primitives += 1
                mode = prim.get("mode", 4)
                if mode != 4:
                    rep.warnings.append(f"Mesh '{m.get('name', '')}' has non-triangle primitives (mode {mode}); they are skipped.")
                    continue
                attrs = prim.get("attributes", {})
                if "POSITION" not in attrs:
                    rep.errors.append(f"Mesh '{m.get('name', '')}' has a primitive without positions.")
                    continue
                n = doc["accessors"][attrs["POSITION"]]["count"]
                rep.vertices += n
                rep.triangles += (doc["accessors"][prim["indices"]]["count"] if "indices" in prim else n) // 3
                rep.has_normals = rep.has_normals and "NORMAL" in attrs
                rep.has_uvs = rep.has_uvs or "TEXCOORD_0" in attrs
                if "indices" in prim:
                    acc = doc["accessors"][prim["indices"]]
                    if acc.get("type") != "SCALAR" or acc.get("componentType") not in (5121, 5123, 5125):
                        rep.errors.append(f"Mesh '{m.get('name', '')}' has triangle indices of the wrong type.")
                        continue
                    idx = read_accessor(doc, binary, prim["indices"])
                    if len(idx) and (int(np.max(idx)) >= n or int(np.min(idx)) < 0):
                        rep.errors.append(f"Mesh '{m.get('name', '')}' has triangle indices outside its vertex list.")
        for i, img in enumerate(doc.get("images", [])):
            mime = img.get("mimeType", "")
            if "uri" in img and not img["uri"].startswith("data:"):
                rep.errors.append(f"Texture image {i} is an external file. Upload the .gltf with its files, or a self-contained .glb.")
            elif mime and mime not in IMAGE_TYPES:
                rep.errors.append(f"Texture image {i} is {mime}; use PNG, JPEG or WebP.")
        for mat in doc.get("materials", []):
            if mat.get("alphaMode") == "MASK":
                rep.warnings.append(f"Material '{mat.get('name', '')}' uses alpha MASK; it is drawn as opaque. Use BLEND for see-through parts.")
        if doc.get("skins"):
            rep.warnings.append("Skinning (bones) is ignored: the model is drawn in its rest pose.")
        if doc.get("animations"):
            rep.warnings.append("Animations are ignored.")
        if not rep.has_normals:
            rep.warnings.append("Some meshes have no normals; smooth normals are computed when the model is loaded.")
        pts = scene_points(doc, binary)
    except AssetError as exc:
        rep.errors.append(str(exc))
        return rep, None
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        rep.errors.append(f"The model's data is inconsistent ({type(exc).__name__}: {exc}).")
        return rep, None
    if not np.all(np.isfinite(pts)):
        rep.errors.append("The model contains invalid (NaN or infinite) coordinates.")
        return rep, None
    rep.bounds_min = [round(float(v), 6) for v in pts.min(0)]
    rep.bounds_max = [round(float(v), 6) for v in pts.max(0)]
    if rep.triangles > MAX_TRIANGLES:
        rep.errors.append(f"The model has {rep.triangles:,} triangles; the limit is {MAX_TRIANGLES:,}. Decimate it.")
    elif rep.triangles > WARN_TRIANGLES:
        rep.warnings.append(f"{rep.triangles:,} triangles is heavy for a CPU renderer on phones; under {WARN_TRIANGLES:,} is recommended.")
    rep.ok = not rep.errors
    return rep, pts
