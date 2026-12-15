# TryOn HTTP API reference (merchant-facing)

The SDK uses three groups of endpoints, and merchants use two of them directly:

| Group | Prefix | Credential | Who calls it |
|---|---|---|---|
| **Public** | `/api/v1/public/` | public key `X-TryOn-Key: pk_...` + allowed `Origin` | the SDK, from shoppers' browsers |
| **Integration** | `/api/v1/integrations/` | secret key `Authorization: Bearer sk_...` | the merchant's **server** (never a browser) |
| Dashboard | `/api/v1/dashboard/` | dashboard sign-in token | the TryOn dashboard (documented live at `/api/docs`) |
| Widget | `/api/v1/widget/` | short-lived session token | the TryOn iframe only — internal, not part of this contract |

OpenAPI for the public and integration groups: `schemas/openapi-public.json`. The running server also serves its complete
generated OpenAPI at `/api/openapi.json` and an interactive explorer at `/api/docs`.

Conventions:

* JSON in and out (`Content-Type: application/json`), UTF-8. Model uploads are `multipart/form-data`.
* Errors: HTTP status plus `{"detail": "message"}`, or `{"detail": {"code": "...", "message": "...", ...}}` for
  the v2 public endpoints and the integration API. Codes are stable; messages may change.
* `product_id` / `productId` is the merchant's product ID (the dashboard's *Product ID (SKU)*), `^[A-Za-z0-9._-]{1,80}$`.
* Rate limits (per server process): public reads 60 burst / 2 per s per key+IP; opening sessions 20 burst / 1 per 2 s
  per key+IP; sign-in 8 burst / 1 per 30 s per IP; model uploads 10 burst / 1 per 20 s per merchant. Over the limit →
  `429` with a `Retry-After` header.
* CORS: the public endpoints and `/sdk/*` answer any origin at the HTTP level (`Access-Control-Allow-Origin: *`, no
  credentials). Access is still decided per request: the key must be valid and the `Origin` must be an allowed domain.

---

## Public API (SDK)

### `GET /api/v1/public/config`

The merchant's widget presentation and which categories this server can track right now.

```json
{
  "widget": {"primary_color": "#111111", "secondary_color": "#f4f1ec", "button_text": "Try on virtually", "logo_url": "",
             "language": "en", "theme": "light", "radius": "soft",
             "modal": {"size": "large", "backdrop_close": true, "backdrop_opacity": 0.58},
             "camera": {"default_mode": "choose", "allow_photo": true, "allow_live": true, "mirror": true},
             "mobile": {"fullscreen": true, "prefer_photo_on_slow_devices": true},
             "behavior": {"show_product_list": true, "show_prices": true, "allow_snapshot": true, "show_quality_notice": true, "same_category_only": true}},
  "tenant": {"name": "WearCap", "public_id": "tnt_3f9a1c2b7e"},
  "categories": [{"key": "sunglasses", "label": "Sunglasses & eyewear", "available": true, "quality": "tracked"},
                 {"key": "headwear", "label": "Caps & hats", "available": true, "quality": "tracked"},
                 {"key": "earrings", "label": "Earrings", "available": true, "quality": "estimated"},
                 {"key": "clothing", "label": "Dresses & clothing", "available": false, "quality": "estimated"}],
  "api_version": "2"
}
```

Errors: `401 invalid_key`, `403 origin_not_allowed`, `429`.

### `POST /api/v1/public/products/resolve`

Request `{"product_ids": ["CAP-001", "CAP-404"]}` (1–200 IDs).

```json
{"products": {
   "CAP-001": {"available": true, "category": "headwear", "name": "Classic Navy Cap"},
   "CAP-404": {"available": false, "reason": "not_found", "message": "This product is not registered in TryOn."}},
 "api_version": "2"}
```

`reason`: `not_found` · `inactive` · `unpublished` · `no_model` · `tracker_unavailable`. An existing product always
includes `category` and `name`.

### `POST /api/v1/public/sessions`

Request `{"product_id": "CAP-001", "sdk_version": "2.0.0"}`. The SDK calls this when a try-on opens.

```json
{"token": "eyJ0aWQiOjEs...", "session_id": "5f0c…", "widget_url": "https://TRYON-HOST/widget?s=…", "expires_in": 1200,
 "product": {"sku": "CAP-001", "product_id": "CAP-001", "name": "Classic Navy Cap", "category": "headwear"},
 "tenant": {"name": "WearCap"}, "api_version": "2"}
```

The token is signed and bound to this merchant, product, session and the page's `Origin`. It expires after
`TRYON_WIDGET_SESSION_MINUTES` (default 20). Errors: `404 not_found|inactive|unpublished`, `409 no_model`,
`503 tracker_unavailable`, `401`, `403`, `429`.

### `POST /api/v1/public/events` (SDK 2.1)

Conversion tracking, sent by `TryOn.track()` from the merchant's own pages (same public key and allowed-origin checks).

```json
{"type": "purchase", "product_ids": ["SUN-001", "CAP-001"], "sessions": ["5f0c…", ""], "order_id": "1001", "value": 2500, "currency": "BDT"}
```

`type` is `add_to_cart` or `purchase`. `sessions[i]` is the try-on session in which `product_ids[i]` was tried on (the SDK
remembers them for 7 days in the shopper's browser), or `""`. A session id only counts when it belongs to this merchant and
that product. Answer `{"ok": true, "recorded": 2}`. Errors: `422 invalid_event`, `401`, `403`, `429`.

### SDK 1.x (kept)

`POST /api/v1/public/availability {"skus": [...]}` → `{"products": {"SKU": {"available": bool}}}` and
`POST /api/v1/public/widget/session {"sku": "..."}` → same answer as `/sessions`, with string `detail` errors.

---

## Integration API (server-to-server, secret key)

Send `Authorization: Bearer sk_...`. Every call works only on the key owner's products; the account is derived from the
key, never from the request. The secret key is shown once, when the account is created or the key is rotated
(*Dashboard → Website integration → API keys*).

| Method & path | Purpose |
|---|---|
| `GET /api/v1/integrations/ping` | `{"ok": true, "tenant": "tnt_…", "name": "…"}`: checks a key. |
| `GET /api/v1/integrations/categories` | Categories, their anchors/slots, and `available_on_server`. |
| `GET /api/v1/integrations/products?category=headwear` | `{"items": [Product…]}` |
| `PUT /api/v1/integrations/products/{product_id}` | Create or update one product (idempotent). Body: `schemas/product.schema.json`. Answer: `{"created": bool, ...Product}`. |
| `GET /api/v1/integrations/products/{product_id}` | Product + `tracking` (current configuration) + `validation` (per slot). |
| `DELETE /api/v1/integrations/products/{product_id}` | Deletes the product and its model files. |
| `POST /api/v1/integrations/products/{product_id}/model` | Multipart upload: `files` (one `.glb`, or `.gltf` + `.bin` + textures, or one `.zip`), optional `slot`, optional `unit`. Answer: `{"asset": Asset, "tracking": TrackingConfig, "tracking_stored": bool}`. |
| `PUT /api/v1/integrations/products/{product_id}/tracking` | Save the placement (`schemas/tracking-config.schema.json`). Answer `{"config", "version"}`. |
| `POST /api/v1/integrations/products/sync` | Many products at once in feed format (`schemas/feed-product.schema.json`), `{"products": [...], "mode": "partial"\|"full"}`. `full` marks products missing from the list as inactive. |

**Product** (as returned):

```json
{"id": 12, "sku": "CAP-001", "product_id": "CAP-001", "external_id": "CAP-001", "name": "Classic Navy Cap", "description": "",
 "price": 29.0, "currency": "USD", "image_url": "https://…", "product_url": "https://…",
 "category": "headwear", "category_label": "Caps & hats", "status": "active", "published": true, "source": "api",
 "attributes": {}, "images": [], "models": [{"asset_id": 40, "slot": "main", "status": "ready", "source": "upload", "format": "glb", "size_bytes": 135168, "name": "cap"}],
 "tryon": {"available": true, "reason": null, "message": ""}}
```

**Asset** (as returned after an upload):

```json
{"id": 40, "name": "cap", "status": "ready", "source": "upload", "category": "headwear", "slot": "main", "format": "glb",
 "size_bytes": 135168, "product_id": 12, "product_sku": "CAP-001",
 "validation": {"format": "glb", "report": {"ok": true, "triangles": 6896, "meshes": 4, "textures": 0, "bounds": {"min": […], "max": […], "size": […]}, "errors": [], "warnings": []},
                "suggested_config": {"schema": "tryon.tracking/1", "category": "headwear", …}, "notes": ["Pivot: …"]}}
```

Upload errors: `422` with `{"detail": {"code": "invalid_request", "message": "...", "report": {...}}}` when the model is
refused (the report says why), `413` when it's too large, `409` when the slot or category doesn't fit.

### Typical automated flow (e.g. a build step of a demo store)

```bash
H="Authorization: Bearer $TRYON_SECRET"
curl -X PUT -H "$H" -H "Content-Type: application/json" http://localhost:8000/api/v1/integrations/products/CAP-001 \
     -d '{"product_id":"CAP-001","name":"Classic Navy Cap","category":"headwear","price":29}'
curl -X POST -H "$H" -F "files=@models/cap-001.glb" http://localhost:8000/api/v1/integrations/products/CAP-001/model
curl -H "$H" http://localhost:8000/api/v1/integrations/products/CAP-001        # tryon.available should be true
# only if the automatic placement needs a correction:
curl -X PUT -H "$H" -H "Content-Type: application/json" http://localhost:8000/api/v1/integrations/products/CAP-001/tracking \
     -d '{"category":"headwear","units":"m","pivot":[0,0,0],"scale":1.02,"offset":[0,0.004,0]}'
```

---

## Widget API: AI recommendations

`POST /api/v1/widget/recommendations` (widget session token). Only when the merchant switched AI recommendations on;
each call is counted for billing and stops at the merchant's monthly cap. Input is the analysis result, never a photo:

```json
{"sku": "CAP-001", "face": {"shape": "oblong", "probabilities": {"oblong": 0.6, "oval": 0.4}}, "body": null, "limit": 6}
```

Answer `{"available": true, "picks": [{"sku", "category", "percent", "label", "style", "reason", "reasons", "basis",
"top_pick", "ai_written?"}], "shopper": {"face_shape": {"key", "label"}} , "ai_written": bool}` or
`{"available": false, "code": "disabled" | "cap_reached", "picks": []}`.

## Widget API: events, live camera, 3D models (3.1)

These are used by TryOn's own widget page; merchants do not call them. Listed because they change what a proxy or a
firewall in front of TryOn must allow.

* `POST /api/v1/widget/events` `{"s": <widget session token>, "events": [{"type", "sku", "detail"}, …]}`: up to 50 events
  in one call (the widget sends them every few seconds and with `navigator.sendBeacon` when the window closes; the token may
  be in the body because a beacon cannot send headers). Answers `{"ok": true, "accepted": n}` at once; the events are
  written in the background. Unknown types are skipped. `POST /api/v1/widget/event` (one event) still works.
* `WS /api/v1/widget/track?s=<token>[&tracker=pose][&wait=1]`: live camera tracked on the server. With `wait=1` a shopper
  who finds every slot taken gets `{"waiting": true, "position": n, "seconds_left": s, "message": "…"}` every two seconds
  until a slot is free (`{"ready": true, …}`) or the wait ends (`{"error": "busy", …}`, close code 1013). Without it,
  `busy` comes at once (3.0 behaviour). No store gets more than its share of the slots.
* 3D model addresses in `bootstrap` are now `/api/v1/widget/assets/{id}/file?t=&v=&p=&k=`: signed for the store and model,
  the same for every shopper for a week (browsers reuse the download) and changed when the file is replaced. 3.0 addresses
  (`?s=<token>`) still work.
* `bootstrap.tracking`: `{"browser": bool, "server": true, "wait": true, "face_model_url", "pose_model_url", "vision_module",
  "wasm_base"}`: whether the widget may track the camera in the browser, and where the files are (`/models/…`,
  `/static/vendor/…`, all on TryOn's own origin).
* `429` responses carry `Retry-After`. Since 3.1 a single store also has a budget across all its shoppers (`TRYON_STORE_RPS`
  or the store's own value); the widget waits and retries once, then shows "Lots of shoppers are trying things on right now".

## Dashboard APIs (3.1)

Used by TryOn's own pages; listed for operators and for anyone automating around them. All need
`Authorization: Bearer <dashboard token>` (from `POST /api/v1/auth/login`).

**Merchant workspace** (`/api/v1/dashboard`, the signed-in store only; row-level security applies):

| Method and path | What it does |
|---|---|
| `GET /home` | today (shoppers, try-ons, add to cart, orders, live cameras), yesterday, last 7 days, plan usage with `state` `none` / `ok` / `near` (80 %+) / `reached` and a message. Shoppers are never blocked by a plan limit. |
| `GET /shoppers?since&until&category&device&mode=photo\|live\|none&outcome=cart\|purchase\|none&sku&cursor&limit=10..100` | anonymous try-on sessions, newest first; `{"items", "next_cursor", "facets"}`. Pass `next_cursor` back as `cursor` for the next page. |
| `GET /shoppers/{id}` | one session: products tried and its events in order (a safe subset of their details). |
| `GET /team`, `POST /team` `{email, name, role}`, `PATCH /team/{user}` `{role}`, `DELETE /team/{user}`, `POST /team/{user}/link` | the store's people. Owners and admins edit; the last owner cannot be removed or demoted; a new member gets a link to set a password (also returned, for when email is not set up). |

**Admin console** (`/api/v1/admin/console`, platform administrators only; every change is in the security log):

| Method and path | What it does |
|---|---|
| `GET /overview` | platform totals, stores that need attention, live cameras, 30-day trend. |
| `GET /stores?q&status&sort&dir&page&per`, `GET /stores/{id}` | stores with usage; one store's detail (usage, limits, keys, team, chart, recent audit). |
| `POST /stores/{id}/status` `{status: "active"\|"suspended", reason}` | suspend (a reason is required and shown to the store) or reactivate. |
| `PUT /stores/{id}/limits` | per-store limits: `plan_name`, `monthly_sessions`, `monthly_live_minutes`, `live_share_pct`, `requests_per_second`, `browser_tracking` (`inherit` / `on` / `off`), `note`; with `change_ai_cap: true` also `ai_monthly_cap`. Empty means the platform default. |
| `POST /stores/{id}/sign-out`, `POST /users/{id}/sign-out` | end every dashboard session of a store's team / of a user. |
| `POST /users/{id}/reset-link` | a one-time password reset link. |
| `POST /stores/{id}/view-as` | a read-only, 30-minute token for that store's workspace (only GET requests are accepted with it). |
| `GET /users`, `GET /plans`, `GET /audit?store&user&action&since&until&page&per`, `GET /search?q` | lists, the security log and the global search. |

**3.2.1:** one sign-in page. `POST /api/v1/auth/login` returns `home` (`/admin` or `/app`); a platform admin without a store
gets `platform: true`, `tenant: null` and a token that only the admin console and `/auth/me`, `/auth/password`,
`/auth/logout-all` accept (store endpoints answer 403 with `detail.code = "platform_session"`). New stores have
`tenant.status = "pending"` until a platform admin approves them (`POST /console/stores/{id}/status {status: "active"}`,
or `"rejected"` with a reason); meanwhile the SDK answers 403. TryOn sends no email: `/auth/forgot` and `/auth/verify`
were removed; `POST /auth/reset` still accepts a reset link made in the admin console.

**3.2 additions**

| Method and path | What it does |
|---|---|
| `POST /api/v1/dashboard/products/{id}/overlay` (multipart `file`) | the product's try-on picture (PNG/WebP with transparency); replaces the current one |
| `PUT /api/v1/dashboard/products/{id}/overlay/placement` `{placement}` | where it sits: `{anchor: [u, v], width_cm, rotate_deg}`, or for clothing `{region, left, right, top, bottom}` (docs/IMAGE_TRYON.md) |
| `DELETE /api/v1/dashboard/products/{id}/overlay`, `GET .../overlay/file` | remove it; the stored picture |
| `PATCH /api/v1/dashboard/products/{id}` `{tryon_mode: "auto"\|"model"\|"image"}` | which try-on shoppers see; products also have `tryon_kind` and `overlay` |
| `POST /api/v1/admin/console/stores` `{store_name, email, owner_name?, plan_key?}` | create a store and its owner; the temporary password is in the answer, once |
| `POST /api/v1/admin/console/users/{id}/set-password` `{password?}` | a new password (random when empty), shown once; signs the user out everywhere |
| `GET/POST /api/v1/admin/console/plan-catalog`, `PUT/DELETE .../plan-catalog/{id}`, `POST /console/stores/{id}/apply-plan` | the plans, and copying a plan's limits to a store |
| `GET/POST /api/v1/admin/console/announcements`, `PUT/DELETE .../announcements/{id}` | the banner in every merchant's workspace (`/auth/me` returns it as `announcement`) |
| `GET /api/v1/admin/console/leads`, `PATCH .../leads/{id}` | "Contact us" requests |
| `GET /api/v1/admin/console/setup` | what is set up on the server and the `.env` line for what is missing |
| `GET /api/v1/site/plans` (public) | the plans shown on the landing page |
| `POST /api/v1/site/contact` (public, rate limited) | a "Contact us" request `{name, email, company?, phone?, website?, plan_key?, message?}` |

Widget products (bootstrap) have `kind`: `model` or `image`; for `image` the `model_url` is the picture's address followed by
`#tryon-image=<width in cm>` and `tracking` is the configuration made from the placement.

`GET /api/v1/admin/system` (3.1) feeds the System page; the 3.0 admin endpoints (`/api/v1/admin/*`) are unchanged.

## Health

`GET /healthz` (process alive), `GET /readyz` (database and face model ready; `503` otherwise), `GET /api/health`
(capabilities). Every response carries `X-Request-ID`; error bodies are `{"detail": ..., "request_id": ...}`.

## Static resources

| Path | Content |
|---|---|
| `/sdk/v2/tryon.js`, `/widget.js` | SDK 2.x (latest 2.x release). |
| `/sdk/{version}/tryon.js` | An exact release (immutable, cached for a year). |
| `/sdk/versions.json` | Releases this server serves. |
| `/sdk/loader.js` | SDK 1.x. |
| `/docs/integration/…` | These documents and schemas, as served by the platform. |
