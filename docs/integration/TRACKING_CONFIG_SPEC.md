# Tracking configuration specification — `tryon.tracking/1`

One JSON object per product says how its 3D model(s) sit on what the tracker finds. TryOn creates one automatically
when the first model is uploaded (from the model's geometry), the dashboard edits it with a live preview
(*Products → product → Try-on configuration*), and the integration API reads/writes it
(`GET/PUT /api/v1/integrations/products/{product_id}/tracking`).

JSON Schema: `schemas/tracking-config.schema.json` (with one example per category). Defaults: `schemas/categories.json`.
The server validates every field. Unknown fields are refused, so a typo can't be silently ignored.

## 1. Fields

| Field | Type | Default | Meaning |
|---|---|---|---|
| `schema` | `"tryon.tracking/1"` | — | Version of this format. |
| `category` | category id | the product's | Must equal the product's category. |
| `anchor` | string | category's first | `eyes` (sunglasses), `crown` (headwear), `earlobes` (earrings), `shoulders` / `hips` (clothing; the region decides which is used). |
| `units` | `m` · `cm` · `mm` · `in` | guessed on upload | Units of the model file's coordinates. |
| `pivot` | `[x, y, z]` metres, ±10 | from geometry | The point **of the model** (after unit conversion, in the model's own axes) that is placed on the anchor. |
| `rotation` | `[rx, ry, rz]` degrees, ±360 | `[0, 0, 0]` | Turns the model into TryOn's axes. Applied X first, then Y, then Z (`R = Rz·Ry·Rx`), about the pivot. |
| `scale` | number 0.05–20 | `1` | Uniform scale, on top of the unit conversion. |
| `offset` | `[x, y, z]` metres, ±1 | `[0, 0, 0]` | Fine adjustment in the anchor frame, after rotation. |
| `occlusion.head` | boolean | `true` for face categories | Hide parts of the model behind the (estimated) head. |
| `options` | object | per category | Section 3. |

## 2. The transform

For every vertex `p` of the file:

```
p_m      = UNITS[units] · p                               (m 1, cm 0.01, mm 0.001, in 0.0254)
p_anchor = R(rotation) · ((p_m − pivot) · scale) + offset
```

TryOn's axes (`p_anchor`): metres, `+x` image right, `+y` up, `+z` towards the camera / out of the face or chest.
The browser (`static/engine/transform.js`) and the server (`tryon.platform.tracking.apply`) implement the same formula;
tests assert both give identical numbers.

Rotation examples: a model exported with `+y` forward and `+z` up (Blender's default) needs `rotation: [-90, 0, 0]`.
A model whose front faces `−z` needs `rotation: [0, 180, 0]`.

## 3. Category options and anchors

The shopper's size and height sliders scale the result (0.8–1.25×) and move it up/down on top of all this.

### Sunglasses — anchor `eyes`
`options: {"tilt_deg": 4}`: pantoscopic tilt (lens bottoms towards the cheeks), −30…30.
Anchor: TryOn 2.0's calibrated bridge point, canonical head `[0, 3.1, 1.9]` cm. Models are normalised on upload,
so `pivot` stays `[0, 0, 0]`.

### Headwear — anchor `crown`
`options: {"tilt_deg": 0, "head_occluder_scale": 0.97}`
* The pivot goes to the **crown band**, canonical `[0, 6.3, −6.0]` cm (≈ `[0, 5.5, −5.2]` real cm from the head's
  canonical origin). The band is tilted −9° about X (front up) plus `tilt_deg` (positive tips the front **down**).
* Rigid on the head: yaw, pitch, roll, position, depth and scale all come from the face's 3D pose.
* A hidden head shape (ellipsoid, canonical centre `[0, 3, −6.2]`, radii `[8.9, 15, 11.2]` cm × `head_occluder_scale`)
  writes depth only. Model parts behind it (the inside back of a cap) disappear. Lower the scale if parts of the hat
  disappear that shouldn't.

### Earrings — anchor `earlobes` (estimated)
`options: {"ears": "both", "hang": "gravity", "face_angle_deg": 65, "mirror_right": true, "lobe_offset_cm": [0, 0, 0]}`
* `ears`: `both`, `left` or `right` (the **wearer's** ears).
* Earlobe point: canonical `[±7.55, −1.45, −3.55]` cm. It's estimated from MediaPipe's face-oval points in front of the
  ears (#234 / #454), not detected. `lobe_offset_cm` moves it (in canonical cm; x is mirrored for the other ear).
* `hang: "gravity"`: the earring stays vertical in the image and turns only with the head's yaw. `"rigid"` follows
  every head rotation.
* `face_angle_deg`: turns the earring's front (`+z`) outwards about the vertical axis.
* `mirror_right`: with a `pair` model, the right ear gets a mirrored copy.
* Hidden by two shapes (the side of the head and the front of the face). An ear turned more than 60° away is not drawn.

### Clothing — anchors `shoulders` (region `upper`, `full`) or `hips` (region `lower`)
`options: {"region": "upper", "reference": {"width_m": 0.36, "length_m": 0.48}, "fit": {"width": 1, "length": 1}, "occlusion": {"arms": true}}`
* `region`: `upper` (tops), `full` (dresses: placed from the shoulders, length measured shoulders → hips), `lower`
  (skirts, trousers: hips → knees). Setting the region resets `reference` to that region's defaults
  (`lower`: `0.28 / 0.42`) unless `reference` is given too.
* `reference.width_m`: the distance between the shoulder (or hip) **joints** on the model. `reference.length_m`: from
  the shoulder-joint midpoint to the hip-joint midpoint (or hips → knees). The garment is scaled by *tracked
  width / reference width*, corrected for the torso's turn, and stretched vertically by *tracked length / reference
  length* (clamped 0.7–1.45).
* `fit.width`, `fit.length`: multipliers 0.5–2 (e.g. 1.08 for a looser look).
* `occlusion.arms`: cut the shopper's upper arms, forearms and hands out of the garment.

## 4. Automatic first configuration

On upload, TryOn reads the model's vertices (file units, node transforms applied) and suggests:

| Category | units | pivot |
|---|---|---|
| sunglasses | from width (or given) | centre of the front, lens plane (then the file is normalised: pivot 0) |
| headwear | from size | horizontal centre of the crown (top half); height of the back of the band |
| earrings | from size | top centre (the attachment point) |
| clothing | from size | top centre minus 5 cm; region `full` if the garment is > 1.4× taller than wide and > 0.8 m tall, else `upper` |

The suggestion comes with notes and is stored as the product's configuration when it's the first model. The upload
answer returns it (`validation.suggested_config`).

## 5. Examples

```json
{"schema": "tryon.tracking/1", "category": "headwear", "anchor": "crown", "units": "m",
 "pivot": [0, 0, 0], "rotation": [0, 0, 0], "scale": 1, "offset": [0, 0.004, -0.003],
 "occlusion": {"head": true}, "options": {"tilt_deg": 4, "head_occluder_scale": 0.97}}
```

```json
{"schema": "tryon.tracking/1", "category": "earrings", "anchor": "earlobes", "units": "mm",
 "pivot": [0, 0.0012, 0], "rotation": [0, 0, 0], "scale": 1, "offset": [0, 0, 0], "occlusion": {"head": true},
 "options": {"ears": "both", "hang": "gravity", "face_angle_deg": 70, "mirror_right": true, "lobe_offset_cm": [0, -0.2, 0]}}
```

```json
{"schema": "tryon.tracking/1", "category": "clothing", "anchor": "shoulders", "units": "m",
 "pivot": [0, -0.05, 0], "rotation": [0, 0, 0], "scale": 1, "offset": [0, 0, 0], "occlusion": {"head": false},
 "options": {"region": "full", "reference": {"width_m": 0.36, "length_m": 0.48}, "fit": {"width": 1.05, "length": 1}, "occlusion": {"arms": true}}}
```

## 6. Validation messages

The API answers `422` with a message naming the field, e.g. `scale must be between 0.05 and 20.`,
`pivot must be a list of three numbers [x, y, z].`, `Unknown option(s) for headwear: ears.`,
`This configuration is for 'headwear' but the product is 'earrings'.`
