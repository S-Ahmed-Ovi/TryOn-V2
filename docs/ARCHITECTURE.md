# Architecture (TryOn 3.1)

## Modules

| Package | Responsibility | Depends on |
|---|---|---|
| `tryon.api` | app factory: lifespan (models, database), security headers, CSP, request IDs, body limits, CORS for the SDK, health; the live-tracking loop and photo decoding shared by the widget | FastAPI |
| `tryon.saas` | tenants, users, keys, products, assets, sessions, events (`models`, `db` with row-level security), business logic (`services`, `catalog`, `ingest`, `ai_service`, `billing_service`), mail | SQLAlchemy, PostgreSQL |
| `tryon.saas.api` | routers: `auth`, `dashboard/` (overview, store, products, assets, widget_settings, integration, analytics, `workspace`: home, shoppers, team), `billing`, `admin` + `console` (the admin console's API), `public` (SDK), `widget`, `integrations` (secret key), `pages` | |
| `tryon.platform` | categories, tracking configuration (`tryon.tracking/1`), asset validation, widget settings, rate limits | NumPy |
| `tryon.recommend` | multi-category ranking (`engine`), face-shape rules (`rules`, `resources/rules.json`), plain-language texts (`explain`, `faces`) | standard library |
| `tryon.ai` | AI-written reasons from Claude, OpenAI or Gemini (urllib, no SDKs) | standard library |
| `tryon.billing` | pricing and invoice lines (`pricing`), payment gateways bKash / SSLCommerz / Stripe (`payments`) | standard library |
| `tryon.vision` | MediaPipe face landmarks, face shape, head pose, body landmarks (CPU) | MediaPipe, OpenCV |
| `tryon.models3d` | GLB read/write, eyewear import normalisation, procedural demo models | NumPy |
| `web/` | landing (+ `static/saas/landing-viewer.js`, `landing-camera.js`), merchant workspace (`app.html`, `static/saas`), admin console (`admin.html`, `static/saas/admin/`), widget (`static/widget`), SDK (`sdk/`), CPU renderer (`static/js/soft3d`), adapters (`static/engine`) | none (plain JS modules) |

`recommend`, `ai` and `billing` contain no web or database code, so their rules are unit-tested without a server.

## Request flow (shopper)

1. The SDK (`/sdk/v2/tryon.js`) on the merchant page calls `/api/v1/public/*` with the public key; the page's `Origin`
   must be an allowed domain. `POST /sessions` returns a short-lived token bound to tenant, product, session and origin.
2. The modal opens `/widget?s=<token>` in an iframe (CSP `frame-ancestors` = that origin only).
3. The widget calls `/api/v1/widget/bootstrap`, then `analyze` (photo, never stored) or the WebSocket `track` (camera
   frames, never stored), and draws the product with the category's adapter on a CPU renderer.
4. If the merchant switched AI recommendations on, the widget sends the analysis result (face-shape probabilities or body
   landmarks, not the photo) to `/api/v1/widget/recommendations`; the call is metered in `ai_usage`.
5. Later, the merchant's page can call `TryOn.track("add_to_cart" | "purchase")`; the SDK attaches the try-on session id
   remembered for that product (7 days, local storage) so Analytics can show try-on → cart → purchase.

## Scale (3.1)

```
shopper's browser ──▶ nginx ──┬─ /static, /demo-models, model files (X-Accel) ─▶ disk
                              ├─ /api/v1/widget/track (WebSocket) ───────────▶ tracking process :8001 (MediaPipe)
                              └─ everything else ────────────────────────────▶ API process :8000
                                                                               │  events ─▶ queue ─▶ writer thread ─▶ PostgreSQL
                                                                               │  dashboards ─▶ daily_rollups (+ today live)
live camera, browser tracking on: MediaPipe runs in the shopper's browser (static/js/browser_tracker.js); no frames leave it
```

| Piece | Where | What it does |
|---|---|---|
| Browser tracking | `static/js/browser_tracker.js`, `static/engine/headpose.js`, `static/vendor/mediapipe-tasks-vision-1.3.0/` | Same face/pose models as the server, same reply JSON (`headPose` = `pose3d.head_pose`, `bodyJson` = `body.body_json`), so adapters are unchanged. On per store (`store_limits.browser_tracking`) or globally (`TRYON_BROWSER_TRACKING`); the server is the fallback. |
| Tracking process | `api/tracking_app.py`, `tracking_main.py` | Only the WebSocket. Slots per process, fair share per store and a waiting line (`api/live_slots.py`); camera time per store in `live_usage`. |
| Event writer | `saas/events_writer.py` | Requests queue events (bounded, drop-oldest, counted) and return; one thread writes each store's batch in one tenant transaction (one multi-row INSERT). Dashboards `drain()` first so a merchant sees their own test at once. |
| Rollups | `saas/rollups.py`, `tryon maintenance`, `tryon rollups` | `daily_rollups` per store/day/dimension; dashboards read them plus today computed live. Raw rows kept `TRYON_RAW_EVENT_DAYS`, deleted only after their days are rolled up. |
| Caches | `saas/caches.py` | Public key → store, allowed domains, store limits, product ids, model paths, "also tried" (TTL 30 s-10 min), cleared by an ORM hook whenever those rows change in the same process. |
| Per-store budget | `deps.store_budget` | A token bucket per store across all its shoppers (SDK + widget), next to the per-key+IP and per-session limits. |
| Model files | `catalog.model_url`, `widget.asset_file` | Signed per store/model/version for a week (cacheable across shoppers); nginx sends the bytes (`TRYON_X_ACCEL`). |
| Metrics | `api/metrics.py`, `api/system_info.py`, `GET /api/v1/admin/system` | Last hour's p50/p95/p99 and 5xx per route group, CPU, memory, pool, queue, caches. In memory, no extra service. |

## Dashboards (3.1)

| | Merchant workspace `/app` | Admin console `/admin` |
|---|---|---|
| Who | a store's team (owner, admin, member, viewer) | platform administrators (`users.is_platform_admin`) |
| Code | `static/saas/app.js` (shell) + `pages/*.js`, loaded per page | `static/saas/admin/boot.js`; `console.js` and the pages are imported only after `/auth/me` says admin |
| API | `/api/v1/dashboard/*` (tenant session, RLS) | `/api/v1/admin/*` (`require_admin`; system session, every action audited) |
| Shared | `core.js` (API, session, `h()`), `shell.js`, `widgets.js` (charts, tables, dialogs, skeletons), `console.css` | same |

* Pages are ES modules imported when first opened; each shows a skeleton first. No `confirm()` / `prompt()`: dialogs are
  in the page (`widgets.confirmDialog`, `formDialog`).
* **View as store**: `POST /api/v1/admin/console/stores/{id}/view-as` returns a 30-minute dashboard token with the claim
  `va`. `deps._dash_ctx_from_token` accepts it only if the user is still a platform admin, gives the role `viewer`, and
  refuses every non-GET request (403). The console keeps the admin's own token in `sessionStorage` (this tab only) and
  restores it when the view ends or expires.
* Shoppers inbox: `tryon_sessions` filtered by indexed columns, keyset paging (`started_at`, `id`); the detail reads the
  session's events with a whitelisted subset of their metadata. Sessions are anonymous by design.

## Image try-on (3.2)

A product's picture is an `assets` row (`asset_type = 'image'`, slot `image`, a WebP in the product's folder) with its
placement in `meta`. `saas/overlay.py` turns the placement into a normal tracking configuration; the widget gets the
picture's address with `#tryon-image=<width cm>` and `js/image_model.js` makes a flat, unlit card model that the category
adapters place exactly like a 3D model. `catalog.tryon_kind()` decides per product (`products.tryon_mode`) whether the
widget gets the 3D model or the picture. Details: docs/IMAGE_TRYON.md.

## Platform data (3.2)

`plans`, `announcements` and `contact_requests` belong to the platform, not to a store: no `tenant_id`, read and written
only through the platform's own (system) connection; the tenant role has no grant on them.

## Security model

* Tenant isolation: every query filters by `tenant_id`; with PostgreSQL row-level security the tenant session also runs as
  the restricted role `tryon_tenant` with `app.tenant_id` set.
* Dashboard logins are HMAC-signed tokens carrying the user's `token_version`; password changes and *Sign out everywhere*
  increment it, which ends every older token. Five wrong passwords lock the account for 15 minutes; per-IP and per-email
  rate limits apply. Reset and confirmation links are signed, expire, and a reset link stops working once used.
* Sensitive actions (sign-in, lock-out, password, keys, AI on/off, invoices, admin actions) go to `audit_log`.
* Every HTML page has a CSP (`script-src 'self'`, plus one hash on `/` and `'wasm-unsafe-eval'` on `/widget` and `/` only, for the in-browser camera tracking), `X-Frame-Options: DENY` (except the widget), `nosniff`,
  `Referrer-Policy`, `Permissions-Policy`, and HSTS when the public URL is https. JSON bodies over 10 MB and uploads
  over the configured limit are refused before they are read.
* Production mode refuses to start with a weak secret, no database, a non-https public URL or missing legal details.

## Data

Migrations: `0001` platform, `0002` multi-category, `0003` account security, AI recommendations, billing, audit log,
`0004` (3.1) store limits, live-camera usage, daily rollups, store status reason, session outcome flags, indexes for the
Shoppers inbox and the security log (built concurrently). Every new table has `tenant_id` and the same row-level-security policy.
Uploaded models and logos live in `TRYON_STORAGE_DIR/<tenant>/…`; back it up together with the database.
