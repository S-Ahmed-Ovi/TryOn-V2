# Products in TryOn

A store keeps its own catalogue. TryOn keeps a **product record per product that can be tried on**, linked by the
store's product ID. TryOn needs to know the product's category, its 3D model(s) and how to place them. Names, prices and
pictures are only used inside the try-on window.

JSON Schemas: `schemas/product.schema.json` (one product, integration API), `schemas/feed-product.schema.json`
(product feed / bulk sync), `schemas/categories.json` (the categories with their default placement).

## Fields

| Field | Type | Required | Notes |
|---|---|---|---|
| `product_id` (shown as *Product ID (SKU)*) | string `^[A-Za-z0-9._-]{1,80}$` | yes | Unique per merchant account. **The SDK opens the try-on with it.** Use the same ID your store uses for the product page. |
| `name` | string ≤ 255 | yes | Shown in the try-on. |
| `category` | `sunglasses` · `headwear` · `earrings` · `clothing` | yes | Decides tracking and rendering (table below). |
| `description` | string ≤ 5000 | no | |
| `price`, `currency` | number ≥ 0, ISO code (default `USD`) | no | Shown in the try-on when *Widget → Show prices* is on. |
| `image_url` | http(s) URL | no | Main picture (product list inside the try-on). |
| `images` | up to 12 URLs | no | Gallery. The first becomes `image_url` when that's empty. |
| `product_url` | http(s) URL | no | Your product page. *View product* in the try-on sends `navigate` to your page, which decides what to do. |
| `published` | boolean (default `true`) | no | `false` turns the try-on off for this product (`reason: unpublished`). |
| `status` | `active` · `inactive` | no | Inactive products can't be tried on. |
| `attributes` | object, ≤ 40 short text/number/boolean values | no | Free metadata (colour, size range, …). It's stored and returned, and doesn't affect rendering. `style` / `frame_shape` help AI recommendations. |
| `model_url` (feed / bulk sync only; also `model_3d_url`, `glb_url`) | `.glb` URL or path | no | Since 3.0.2: on each synchronisation TryOn downloads the model **from your own website** (same host as the connected store; other hosts are refused) for products that have no model yet. A model you uploaded or picked in the dashboard is never replaced; a model that came from the feed is replaced when its address changes. |
| `overlay_image_url` (feed / bulk sync only; also `tryon_image_url`) | `.png` / `.webp` URL or path | no | Since 3.2: a picture with a transparent background for **image try-on** (products without a 3D model), from your own website like `model_url`. Imported with the default placement; a picture uploaded in the dashboard is never replaced. See docs/IMAGE_TRYON.md. |

**Read-only fields in answers:** `id` (TryOn's internal number, used by dashboard URLs), `source` (`manual` = created
in the dashboard, `api` = created with the secret key, `sync` = from a product feed), `models` (per slot), `tryon`
(`{available, reason, message}`), `category_label`.

## Categories

| `category` | Tracker | Model slots | Tracking quality | Notes |
|---|---|---|---|---|
| `sunglasses` | face (MediaPipe Face Landmarker, on the TryOn server) | `main` | tracked | The original TryOn experience (face shape + ranking) is kept. |
| `headwear` | face | `main` | tracked | Caps, hats, beanies: rigidly on the head. |
| `earrings` | face | `pair`, or `left` + `right` | **estimated** | Earlobes are estimated from the face, not detected; this is shown to the shopper. |
| `clothing` | body (MediaPipe Pose Landmarker) | `main` | **estimated** | A fitted 3D overlay, not cloth simulation. Needs the pose model on the server (`fetch_models`), else `tracker_unavailable`. |

## Ways to create products

1. **Dashboard → Products → New product** (manual).
2. **Integration API** `PUT /api/v1/integrations/products/{product_id}` (secret key), idempotent.
3. **Product feed**: *Website integration → Connect your store's product feed*. TryOn pulls JSON from your store
   (`GET <store>/<path>` with your bearer token). Or push the same format to `POST /api/v1/integrations/products/sync`.
   Feed items: `id`, `sku` (becomes the product ID), `name`, `price`, `currency`, `image_url`/`images`, `category`,
   `tryon_category`, `is_active`, `variants`. For **new** products, the TryOn category is `tryon_category` if given,
   else guessed from your `category` text ("Caps" → headwear, "Dresses" → clothing, …), else `sunglasses`. Change it later
   in the dashboard; synchronisations never overwrite it.

Products from a feed are owned by the feed: name, price, images and status change there. TryOn-owned fields
(`category`, `published`, gallery, `attributes`, models, placement) can always be changed in TryOn.

## Readiness rules

A product can be tried on (`tryon.available` / `isAvailable → available`) when **all** of these hold:

1. it exists in this merchant account (`not_found`),
2. `status` is `active` (`inactive`) and `published` is true (`unpublished`),
3. it has a ready model in one of its category's slots (`no_model`),
4. the server has the tracker for the category (`tracker_unavailable`).

## Example

```json
{"product_id": "DRS-001", "name": "Wine A-line Dress", "category": "clothing", "price": 89, "currency": "USD",
 "image_url": "https://weardress.example/img/drs-001.jpg", "product_url": "https://weardress.example/p/drs-001",
 "attributes": {"colour": "wine", "length": "midi"}}
```
