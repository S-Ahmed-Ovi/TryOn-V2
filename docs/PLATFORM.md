# TryOn platform: architecture, data and limitations

## 1. Assessment of the code this started from

The starting point was a single-site FastAPI app: face-shape analysis, a rules engine, a 24-frame catalogue held in JSON files,
a 2D try-on and a CPU-only 3D try-on (a JavaScript software renderer + server-side face tracking over WebSocket).
It had **no database, no users, no tenants, no authentication, and one global catalogue**. The 3D code was good and is reused as is
(`TryOnStage`, `LiveTryOn`, the GLB loader, the head-pose tracker). Gaps that had to be filled: tenant-aware storage of
products/models/settings, an embeddable script, a hosted widget with its own session security, product synchronisation, and a dashboard.
Since 3.0 the original sunglasses studio (`/studio`, `/api/analyze`, `/api/track`) and its 24-frame catalogue are removed;
the platform's demo library (`data/demo_models/`) has models of all four categories, including two sunglasses.

## 2. Components

```
 Retailer's website ──(script tag)──►  /sdk/loader.js  ──►  POST /api/v1/public/availability  (public key + Origin check)
        ▲                                   │                POST /api/v1/public/widget/session  → short-lived token
        │ postMessage (origin-checked)      ▼
        └───────────────  <iframe src="/widget?s=TOKEN">  ── GET /api/v1/widget/bootstrap, /assets/{id}/file, WS /track
 TryOn dashboard (/app) ── /api/v1/dashboard/*  (Bearer login token)
 Retailer's product feed  ◄── pulled by "Sync products" (Bearer token)      or      POST /api/v1/integrations/products/sync (sk_ key)
 PostgreSQL tryon_db  ·  storage/ (local files)
```

* `src/tryon/saas/` backend (models, services, security, API routers) · `src/tryon/web/` front-ends (landing, dashboard, widget, SDK) ·
  `migrations/` Alembic · `src/tryon/saas/sql/0001_initial.sql` the schema.

## 3. Database

`tryon_db` is the only database TryOn uses. Tables: `users`, `tenants`, `tenant_members`, `api_keys`, `connected_stores`,
`allowed_domains`, `products`, `product_variants`, `assets`, `widget_settings`, `events`.

* Every tenant-owned table has `tenant_id`; uniqueness is per tenant (`(tenant_id, sku)`, `(tenant_id, external_product_id)`).
* **Isolation is enforced twice.** (1) Application code always filters on the tenant taken from the login token / API key / widget
  session — never from a request body. (2) PostgreSQL **row-level security**: tenant sessions run `SET LOCAL ROLE tryon_tenant` and
  `app.tenant_id`, so the database refuses other tenants' rows even if a query forgot the filter. Sign-up, login and key lookup use an
  unscoped "system" session. At start-up TryOn probes whether RLS works; if not it says so and continues with the application-level filter.
* Create/upgrade with `alembic upgrade head`. The migration executes `src/tryon/saas/sql/0001_initial.sql`, which you can also read or run with `psql`.

## 4. Synchronisation

The retailer's website is the source of truth for **name, SKU, description, price, images, variants and active status**.
TryOn owns **tenant id, 3D model assignments, try-on `published` switch and widget settings**.

* Matching key per tenant: external product id, then SKU. A repeated sync updates rows in place (`created / updated / unchanged / deactivated` are reported).
* A sync **never touches assets, widget settings or `published`**, so 3D assignments are never lost. Products missing from a *full* feed are marked inactive, not deleted.
* New products get a model by SKU: first an **unassigned model the tenant uploaded** (matching `sku_hint`), then the **demo library**
  (platform-owned GLBs copied into the tenant's storage). Products without a model stay in the list and the SDK disables their button.
* Bad rows are reported in the result (`errors`) and skipped; one bad product does not abort the sync.

## 5. Widget, SDK and security

* The SDK needs only the **public key**. It can list availability and open a widget session; nothing else. Calls are accepted only when the browser `Origin` matches the tenant's **allowed domains** (CORS headers are limited to `/api/v1/public/*` and `/sdk/*`).
* A widget session is a signed token (default 20 min) bound to tenant, SKU and origin. The `/widget` page is served with `Content-Security-Policy: frame-ancestors <that origin>`; model files and the tracking socket require the same token and only serve that tenant's published, ready assets.
* `postMessage` between SDK and widget carries a namespace/version, and both sides check `event.origin`, `event.source` and the message shape.
* Secret keys are stored as SHA-256 hashes, shown once and rotatable. Passwords use scrypt. Uploaded logos are served with a locked-down CSP.
* SDK events on `window`: `tryon:opened`, `tryon:closed`, `tryon:navigate`. API: `TryOn.open(sku)`, `TryOn.close()`, `TryOn.refresh()`.

## 6. Completed features

Landing page · registration/login · tenant creation with keys · dashboard overview with onboarding checklist and connection status ·
website connection + allowed domains · product list and **Sync products** · 3D assets (upload, demo library, preview, assign, delete) ·
widget customisation with live preview (colours, text, logo, theme, corners) · script/button instructions · analytics (widget opens, sessions, top products) ·
simple platform-admin page (tenants, suspend/activate) · JS SDK loader · hosted iframe widget · push-sync endpoint · Alembic migrations · tests.

## 7. Known limitations (prototype)

* **Local only.** Files live in `storage/`; there is no CDN/S3. Auth tokens are Bearer tokens kept in `localStorage`; there is no e-mail verification, password reset, MFA or rate limiting.
* The sync **pulls any URL the retailer enters**, from the server. That is fine on a developer machine, but a hosted product would need an allow/deny list for private addresses (SSRF protection).
* The feed access token is stored **in plain text** in `connected_stores` (the server has to send it back to the retailer's feed). Encrypt it (KMS/secret manager) before hosting.
* The widget runs the **3D** try-on only. Live camera uses a server-side face tracker, limited by `TRYON_MAX_LIVE`.
* Roles are minimal (owner + platform admin); there is one tenant per user.
* Analytics are simple event counts.
* Not run in the build sandbox: the Python backend could not be executed there (packages could not be installed). It was reviewed, compiled and linted, and the SQL schema/RLS was exercised on a real PostgreSQL 16. Run the tests in the README on your machine first.
