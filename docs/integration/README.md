# TryOn integration contract

This folder is everything an independent store needs to add virtual try-on: the SDK, the HTTP API, the product and
3D-model formats, placement, events and versioning. It doesn't require reading TryOn's source code. The running
platform serves the same files at `http(s)://TRYON-HOST/docs/integration/`.

| Document | Read it when you… |
|---|---|
| [PUBLIC_SDK_SPEC.md](PUBLIC_SDK_SPEC.md) | put the try-on on web pages (script tag, buttons, `TryOn.open`, events, errors) |
| [API_REFERENCE.md](API_REFERENCE.md) | call TryOn from a browser (public key) or from your server (secret key) |
| [PRODUCT_SCHEMA.md](PRODUCT_SCHEMA.md) | register products: fields, categories, readiness rules |
| [MERCHANT_AUTH.md](MERCHANT_AUTH.md) | set up an account, keys and allowed domains |
| [ASSET_FORMAT_SPEC.md](ASSET_FORMAT_SPEC.md) | make or export 3D models (formats, axes, units, origins per category) |
| [TRACKING_CONFIG_SPEC.md](TRACKING_CONFIG_SPEC.md) | adjust how a model sits on the face / body |
| [WIDGET_EVENTS.md](WIDGET_EVENTS.md) | track what shoppers do, or need the iframe protocol |
| [VERSIONING.md](VERSIONING.md) | pin versions and plan upgrades |
| [INTEGRATION_EXAMPLE.html](INTEGRATION_EXAMPLE.html) | want a working page to copy |

Machine-readable (`schemas/`): `openapi-public.json`, `tryon-sdk.d.ts`, `tracking-config.schema.json`,
`product.schema.json`, `feed-product.schema.json`, `widget-events.schema.json`, `asset-validation.schema.json`,
`categories.json`, `widget-settings.json`.

## The whole integration in five steps

1. **Account**: sign up at `TRYON-HOST/app` (or `scripts/seed_merchant.py` locally). Note the **public key**
   (`pk_…`), and keep the **secret key** (`sk_…`, shown once) on your server only.
2. **Allowed domains**: add every origin your store runs on (`localhost:5173`, `shop.example.com`).
3. **Products**: create them with the product IDs your store uses (dashboard, or
   `PUT /api/v1/integrations/products/{id}`), each with a `category`: `sunglasses`, `headwear`, `earrings` or `clothing`.
4. **3D models**: upload a `.glb` per product (dashboard, or `POST /api/v1/integrations/products/{id}/model`), made
   following `ASSET_FORMAT_SPEC.md` § 4. Check the preview under *Try-on configuration* and click *Test in widget*.
5. **Web page**:
   ```html
   <script src="https://TRYON-HOST/sdk/v2/tryon.js" data-public-key="pk_…" defer></script>
   <button data-tryon-product-id="CAP-001">Try it on</button>
   ```

## Quick facts for store developers

* The store **never** implements tracking or rendering. It passes product IDs; TryOn picks the category's renderer.
* One script works for every category and every merchant. Nothing is specific to one store.
* Development: TryOn runs at `http://localhost:8000`. Store pages on `http://localhost:<port>` can use the live camera
  (localhost is a secure context). Production needs HTTPS for the camera.
* Clothing needs the body-tracking model on the TryOn server (`fetch_models.bat`). Without it, clothing products
  report `tracker_unavailable` instead of pretending.
* Earring and clothing placement is **estimated** (ears aren't detected; garments are fitted overlays, not cloth
  simulation). The try-on says so to shoppers.
