# 3D asset format specification

How to make (or export) 3D models that TryOn accepts, and how TryOn interprets them. TryOn does **not** assume
that models share a coordinate system or origin. Each product has a tracking configuration (`TRACKING_CONFIG_SPEC.md`)
that converts the model's own units, axes and origin into TryOn's. If you follow the **authoring conventions** in
section 4, the automatic configuration works as is and no tuning is needed.

## 1. Accepted files

| Upload | Accepted | Stored as |
|---|---|---|
| Binary glTF 2.0 | one `.glb` | as uploaded |
| glTF 2.0 + resources | one `.gltf` plus every file it names (`.bin`, `.png`, `.jpg`, `.webp`), uploaded together | packed into one `.glb` (buffers merged, images embedded) |
| ZIP | one `.zip` containing either of the above (sub-folders are fine; `__MACOSX` and dot-files are ignored) | packed into one `.glb` |

Limits: packed `.glb` ≤ `TRYON_MAX_GLB_MB` (15 MB as shipped in `.env.example`); a whole upload ≤
`TRYON_MAX_ASSET_UPLOAD_MB` (60 MB); ≤ 200 files in a zip; ≤ **300,000 triangles** (refused above), **≤ 80,000 recommended**
(a warning above). Rendering runs on the shopper's CPU, so lighter models mean smoother live try-on on phones. Aim for
5–30k triangles for headwear, earrings and garments.

`.gltf` references must be relative file names inside the upload (`textures/cap.png` is fine). Absolute paths, `..`,
URLs and drive letters are refused. Base64 `data:` URIs are accepted.

## 2. What the renderer supports

| Feature | Support |
|---|---|
| Triangle meshes (mode 4), indexed or not | ✓ (other primitive modes are skipped, with a warning) |
| Node hierarchy with TRS or matrix transforms | ✓ (applied) |
| `POSITION`, `NORMAL`, `TEXCOORD_0`, `COLOR_0` | ✓ (missing normals are computed, smooth) |
| PBR metallic-roughness: `baseColorFactor`, `baseColorTexture`, `metallicFactor`, `roughnessFactor`, `emissiveFactor` | ✓ |
| `alphaMode: "BLEND"` (lenses, gems, sheer fabric) | ✓ (sorted, blended) |
| `alphaMode: "MASK"` | drawn **opaque** (warning). Use `BLEND` for see-through parts. |
| `doubleSided` | ✓ (use it for single-surface cloth and brims) |
| Textures | PNG, JPEG, WebP, embedded. Downscaled to 1024 px on the longest side when loaded. |
| Normal / occlusion / metallic-roughness **textures** | ignored (the factors are used) |
| `KHR_materials_*`, `KHR_texture_transform`, `KHR_lights_punctual` | ignored (warning), the model still loads |
| `KHR_draco_mesh_compression`, `EXT_meshopt_compression`, `KHR_texture_basisu` (KTX2), `KHR_mesh_quantization` | **refused**: export without them |
| Skins (bones), morph targets, animations | ignored: the model is drawn in its rest pose |
| Cameras, lights in the file | ignored (TryOn lights the scene) |

Every upload gets a **validation report**: format, meshes, triangles, vertices, materials, textures, extensions,
bounds and size, plus errors and warnings. It's shown in the dashboard and returned by the API
(`schemas/asset-validation.schema.json`). A model with errors is refused and nothing is stored.

## 3. TryOn's frame and units

After the tracking configuration is applied, every model is in **metres**, in the frame of its category's **anchor**:

* `+x` towards the **image right** when the wearer faces the camera (the wearer's left in a normal photo),
* `+y` **up**,
* `+z` **forward**, towards the camera / out of the wearer's face or chest,
* right-handed, like glTF. (glTF's own "+z forward" convention for assets is the same direction.)

Units: TryOn reads the file's units from the configuration (`m`, `cm`, `mm`, `in`). On upload it **guesses** them from the
model's size and the category's plausible size range: sunglasses 10–20 cm, headwear 14–60 cm, earrings 0.4–16 cm,
clothing 20–190 cm. It warns when the result looks wrong. glTF is metres by specification, so prefer metres.

## 4. Authoring conventions per category (use these and no tuning is needed)

Model at **real size**, in metres, with the origin and axes below. The automatic configuration is then `pivot` ≈ 0,
`rotation` 0, `scale` 1.

### Sunglasses (`sunglasses`, slot `main`)
Unchanged from TryOn 2.0. Origin at the **middle of the bridge, at pupil height, on the lens
plane**. `+z` forward, temples running towards `−z`. Front width 120–160 mm. Lenses as a separate `BLEND` material. Uploaded
sunglasses are normalised into this convention automatically (front found, centred, scaled).

### Caps and hats (`headwear`, slot `main`)
* Origin at the **centre of the head opening, at the height of the band** (the lowest point of the crown at the back).
* `+y` up through the crown, `+z` towards the **front** (a cap's brim points to `+z`).
* Inner opening of a typical size-57–59 head: about **17.5–18.5 cm wide (x) × 20–21 cm long (z)**. TryOn's head shape is
  about 15.5 × 19.5 cm, so the hat sits on it with a little room.
* Include the inside (lining) if it can be seen. Brims: give them thickness, or mark the material `doubleSided`.
* Placement: TryOn puts the origin on the **crown band** of the tracked head, centred over the skull (canonical
  `[0, 6.3, −6.0]` cm, see TRACKING_CONFIG_SPEC). The band plane is tilted 9° (front higher than back), so the front of
  a 20 cm-long opening sits about 5 cm above the eye line. Adjust with `options.tilt_deg` and `offset`.

### Earrings (`earrings`, slots `pair` or `left` + `right`)
* Origin at the **piercing point** (where the post goes through the earlobe). The earring hangs towards **`−y`**.
* The decorative **front faces `+z`**, as in a product photo. TryOn turns it outwards by `options.face_angle_deg` (65°).
* Real size (a 3 cm hoop is 0.03 m tall).
* One model for both ears: upload to slot **`pair`**. The right ear gets a mirrored copy unless `mirror_right` is false.
  Asymmetric pairs: upload slot **`left`** (wearer's left ear) and **`right`**. A `pair` upload replaces left/right and
  the other way round.
* Placement is **estimated**: TryOn doesn't detect ears. It puts the origin on an earlobe point derived from the tracked
  head (about 1.8 cm below and 1 cm behind the face edge in front of the ear). Earrings hang straight down (`hang:
  "gravity"`) and are hidden when that side of the head turns away. Fine-tune with `options.lobe_offset_cm`.

### Dresses and clothing (`clothing`, slot `main`)
* Author on a **reference body** standing straight, arms slightly away from the body (A-pose), garment hanging naturally:
  * **upper body / full length** (`region: "upper"` or `"full"`): origin at the **midpoint between the shoulder joints**.
    The shoulder joints are **0.36 m** apart, and the shoulder-joint midpoint is **0.48 m** above the hip-joint midpoint.
    The shoulder joint is roughly 5 cm below the top of the shoulder, so the neckline/straps start about 5 cm above the origin.
  * **lower body** (`region: "lower"`): origin at the **midpoint between the hip joints**. The hip joints are **0.28 m**
    apart, and the knees are **0.42 m** below.
* `+y` up, `+z` = the front of the garment.
* If your reference body differs, put its measurements in `options.reference` (`width_m`, `length_m`).
* Prefer sleeveless or short-sleeve garments. Sleeves are rigid and don't follow bent arms.
* Use `doubleSided` materials for single-layer cloth.
* What TryOn does: places the origin on the tracked shoulder (or hip) midpoint. It turns the garment with the torso
  (roll from the shoulder line and torso axis, yaw from shoulder depth, ±50°), scales it by tracked/reference shoulder
  (or hip) width and stretches it vertically to the tracked torso (or thigh) length (0.7–1.45×). It then cuts the
  shopper's forearms, hands and upper arms out of the garment where they cover it. It doesn't drape, fold or simulate cloth.

## 5. Tracking metadata in the file (optional)

TryOn doesn't need metadata in the file; the configuration is stored next to the model. A tool may still write a hint
in `asset.extras.tryon`, which TryOn preserves:

```json
"asset": {"version": "2.0", "generator": "WearCap exporter", "extras": {"tryon": {"category": "headwear", "unit": "m", "sku": "CAP-001"}}}
```

The authoritative placement is always the product's tracking configuration (API: `GET/PUT
/api/v1/integrations/products/{id}/tracking`).

## 6. Category identifiers

`sunglasses`, `headwear`, `earrings`, `clothing`. Lower-case and stable. New categories may be added in 2.x (see
`VERSIONING.md`). Integrations must ignore categories they don't know.

## 7. Checklist before uploading

- [ ] glTF 2.0, `.glb` preferred, no Draco/meshopt/KTX2
- [ ] metres, real size, origin and axes as in section 4
- [ ] under 80k triangles, textures ≤ 2048 px (1024 is enough)
- [ ] see-through parts use `alphaMode: BLEND`; thin parts are `doubleSided` or have thickness
- [ ] upload, read the report, open *Try-on configuration* and check the preview on the reference head/body, then *Test in widget*
