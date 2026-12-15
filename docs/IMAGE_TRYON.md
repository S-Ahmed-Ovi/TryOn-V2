# Image try-on (TryOn 3.2)

You can let shoppers try a product on with a **picture** of it, without a 3D model. A 3D model still looks best. A
picture gets a product live the same day.

## For merchants

1. Open **Products**, then the product, then **Image try-on**.
2. Upload a picture:
   * **Best:** a PNG or WebP with a transparent background, showing only the product, straight from the front.
   * **Also fine:** a photo on a plain white or one-colour background. Switch on **Remove plain background** and move
     *Tolerance* until the edges look clean in the preview.
   * **Sunglasses:** the frames from the front, with the lenses level.
   * **Caps and hats:** a straight front view.
   * **Earrings:** **one** earring, hanging straight. TryOn shows it on both ears and mirrors it for the other ear.
   * **Clothing:** the garment laid flat or on a hanger, front view.
3. Mark where it sits.
   * **Sunglasses, caps and earrings:**
     1. Click on the picture where it touches the face: the middle of the bridge, the band at the forehead, or the hook.
     2. Enter its **real width** in cm.
     3. Use **Rotate** if the photo is a little tilted.
   * **Clothing:**
     1. Choose the garment type.
     2. Drag the orange lines onto the shoulder seams. For skirts and trousers, use the hip edges.
     3. Drag the green lines onto the shoulder line and the hip line. For skirts and trousers, use the waist and knee height.
4. Check the preview on the reference head or body, then click **Save placement**.
5. Click **Test in widget**.

**Try-on uses** decides what shoppers see when a product has both a 3D model and a picture:

| Setting | What shoppers see |
|---|---|
| Automatic | The 3D model if there is one, otherwise the picture |
| 3D model only | Only the 3D model |
| Image only | Only the picture |

**What to expect:** the picture is flat. It follows the face or body, its distance and its tilt. When the head turns
far to the side, it looks like a card seen from the side. The widget's size and height sliders work as they do for 3D.

## From a store feed

Add `overlay_image_url` to a product in your feed:

```json
{"id": "SUN-1", "sku": "SUN-1", "name": "Round tortoise", "overlay_image_url": "/images/tryon/SUN-1.png"}
```

* The picture must be a `.png` or `.webp` on the store's own website, at the address you connected.
* **Synchronise** imports it and starts from the default placement.
* A picture you uploaded in the dashboard is never replaced by the feed.

## How it works

| Part | Where |
|---|---|
| Stored picture | The upload is checked, cropped to the product, resized to at most 1024 px and stored as WebP. It is an `assets` row with `asset_type = 'image'` and `slot = 'image'`, with `meta.placement`. |
| Placement → configuration | `saas/overlay.py` turns the placement into an ordinary `tryon.tracking/1` configuration in `cm` units. The pivot is the anchor point on a card as wide as the product. |
| Clothing size | The card is sized so that the marked shoulder seams are 36 cm apart, the reference distance between shoulders. |
| What the widget gets | The picture's address with `#tryon-image=<width cm>` at the end. `js/image_model.js` turns the picture into a flat model, and the normal category adapter places it. |
| Drawing | The picture is drawn unlit, so it keeps its own colours. |
| Tests | `tests/test_overlay.py`, `tests/test_image_tryon_integration.py`, `tests/js/image.test.mjs` |
| Server and browser agree | `tests/js/fixtures/image_configs.json` checks that the server and the browser make the same configuration. Regenerate it with `tools/make_image_fixtures.py` after changing `overlay.py`. |
