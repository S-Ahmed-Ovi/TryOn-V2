# Rendering and tracking technology: Banuba and the alternatives

Researched December 2026 from the vendors' own public pages (links at the end). Nothing here was tested with a Banuba
licence: **no Banuba token was available, so no Banuba integration was built or claimed.**

## 1. Banuba

| Question | Finding |
|---|---|
| Web SDK | "Web AR SDK", npm package `@banuba/webar`: a `Player` applies an `Effect` to the camera in the browser. Runs on the shopper's device. |
| Browser support | Browsers with **WebGL 2.0** (Chrome, Firefox, Safari; desktop, Android, iOS) per Banuba's page. |
| Licensing | A **client token** is required. 14-day trial token on request. Commercial pricing is custom (platforms, features, monthly active users). Banuba says the Web licence is bound to a domain. An expired token adds a watermark and blur. |
| Categories (vendor claims) | Glasses, hats and jewellery are advertised for the Web AR SDK. Banuba's jewellery page mentions placement and simulated gravity. Clothing on the web is **not** documented as a Web AR SDK feature; the "full outfit" quote on Banuba's comparison blog refers to other vendors. |
| Assets | Try-ons run as Banuba *effects*. The basic-integration page shows a `Player` and an `Effect` but doesn't document the effect format. Turning merchants' GLB files into effects is a separate production step that wasn't verified. |
| Other product | "TINT" is a hosted try-on widget (CDN script tag or Shopify app) with Banuba's own catalogue digitisation. |

**Fit for TryOn:** Banuba is a client-side, licensed, effect-based engine. Using it would mean (a) a token per merchant
domain or a platform licence covering every merchant's domain, (b) converting each uploaded GLB into a Banuba effect,
(c) requiring WebGL 2 on shoppers' devices, and (d) moving tracking into the shopper's browser. It doesn't cover
clothing on the web. **Decision:** not integrated (no licence; unequal category coverage), but the adapter architecture
leaves a clean place for it: a `BanubaHeadwearAdapter` implementing the same interface (`load / render / reset /
dispose`) with a client-side tracker instead of the server one. Section 4 lists what that would need.

## 2. What TryOn uses (and why)

| Need | Chosen | Why |
|---|---|---|
| Face pose (sunglasses, headwear, earrings) | **MediaPipe Face Landmarker** (Apache-2.0, bundled), on the TryOn server's CPU | Already in TryOn and calibrated. Gives a metric 3D head pose (facial transformation matrix) and 478 landmarks. No client GPU needed. |
| Body pose (clothing) | **MediaPipe Pose Landmarker** (33 landmarks + world coordinates), on the server | The standard open model for body landmarks. Installed by `scripts/fetch_models.py`. |
| Rendering | TryOn's own **CPU software renderer** (`static/js/soft3d`), in the shopper's browser | Already in TryOn. Runs everywhere, including old phones and browsers without WebGL. Identical output in Node, which makes it testable. Supports PBR factors, textures, transparency, depth-only occluders. |
| Body segmentation | not used yet | MediaPipe Image Segmenter (selfie multiclass) could replace the arm capsules with a pixel-accurate person/skin mask. See section 4. |
| Three.js / WebGL | not used | Would be faster for large garments but needs WebGL. The adapter interface allows a WebGL renderer later without changing the SDK, API or store integrations. |

## 3. Honest capability table

| Category | Tracking | Rendering | Known limits |
|---|---|---|---|
| Sunglasses | tracked head pose | real 3D, see-through lenses, temples hidden behind the head | unchanged from TryOn 2.0 |
| Headwear | tracked head pose (yaw/pitch/roll/position/depth) | real 3D, inside hidden by a head shape | top/back of the head are a fitted shape; hair isn't simulated |
| Earrings | **estimated** earlobe points on the tracked head | real 3D, hanging with gravity, hidden behind the head and face when turned away | ears aren't detected; hair over the ear isn't detected; no swinging |
| Clothing | tracked body landmarks (shoulders, hips, knees, arms) | real 3D garment placed, turned, scaled and stretched to the torso; arms cut out in front | **not cloth simulation**: no draping, folds, skinning to bent arms or body-shape fitting |

## 4. Paths to go further

* **Banuba**: obtain a token; add `@banuba/webar` to the widget page only (never to stores); write adapters that
  load Banuba effects for headwear/earrings; add an "effect" asset type next to GLB; keep the server trackers as a fallback.
* **Pixel-accurate occlusion for clothing**: add MediaPipe Image Segmenter (`selfie_multiclass_256x256`) on the server,
  send a low-resolution body/skin mask with each body result, and composite skin over the garment instead of capsules.
* **Garment skinning**: rig garments to a standard skeleton (glTF skins), drive it with Pose Landmarker world
  landmarks, and add a GPU renderer (WebGL) for skinned meshes.
* **Ear detection**: a dedicated ear-landmark model would turn earrings from "estimated" into "tracked".

## Sources

* Banuba Web AR SDK: https://www.banuba.com/webar-sdk
* Banuba Web AR SDK pricing (vendor blog): https://www.banuba.com/blog/web-ar-sdk-pricing
* Banuba token management: https://docs.banuba.com/far-sdk/tutorials/capabilities/token_management
* Banuba basic integration (Web): https://docs.banuba.com/far-sdk/tutorials/development/basic_integration
* Banuba virtual jewellery: https://banuba.com/virtual-try-on-jewelry
* MediaPipe Pose Landmarker (models, outputs): https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker
