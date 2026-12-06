# Architecture (TryOn 3.0)

## Modules

| Package | Responsibility | Depends on |
|---|---|---|
| `tryon.api` | app factory: lifespan (models, database), security headers, CSP, request IDs, body limits, CORS for the SDK, health; the live-tracking loop and photo decoding shared by the widget | FastAPI |
| `tryon.saas` | tenants, users, keys, products, assets, sessions, events (`models`, `db` with row-level security), business logic (`services`, `catalog`, `ingest`, `ai_service`, `billing_service`), mail | SQLAlchemy, PostgreSQL |
| `tryon.saas.api` | routers: `auth`, `dashboard/` (overview, store, products, assets, widget_settings, integration, analytics), `billing`, `admin`, `public` (SDK), `widget`, `integrations` (secret key), `pages` | |
| `tryon.platform` | categories, tracking configuration (`tryon.tracking/1`), asset validation, widget settings, rate limits | NumPy |
| `tryon.recommend` | multi-category ranking (`engine`), face-shape rules (`rules`, `resources/rules.json`), plain-language texts (`explain`, `faces`) | standard library |
| `tryon.ai` | AI-written reasons from Claude, OpenAI or Gemini (urllib, no SDKs) | standard library |
| `tryon.billing` | pricing and invoice lines (`pricing`), payment gateways bKash / SSLCommerz / Stripe (`payments`) | standard library |
| `tryon.vision` | MediaPipe face landmarks, face shape, head pose, body landmarks (CPU) | MediaPipe, OpenCV |
| `tryon.models3d` | GLB read/write, eyewear import normalisation, procedural demo models | NumPy |
| `web/` | landing, dashboard (`static/saas`), widget (`static/widget`), SDK (`sdk/`), CPU renderer (`static/js/soft3d`), adapters (`static/engine`) | none (plain JS modules) |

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

## Security model

* Tenant isolation: every query filters by `tenant_id`; with PostgreSQL row-level security the tenant session also runs as
  the restricted role `tryon_tenant` with `app.tenant_id` set.
* Dashboard logins are HMAC-signed tokens carrying the user's `token_version`; password changes and *Sign out everywhere*
  increment it, which ends every older token. Five wrong passwords lock the account for 15 minutes; per-IP and per-email
  rate limits apply. Reset and confirmation links are signed, expire, and a reset link stops working once used.
* Sensitive actions (sign-in, lock-out, password, keys, AI on/off, invoices, admin actions) go to `audit_log`.
* Every HTML page has a CSP (`script-src 'self'`), `X-Frame-Options: DENY` (except the widget), `nosniff`,
  `Referrer-Policy`, `Permissions-Policy`, and HSTS when the public URL is https. JSON bodies over 10 MB and uploads
  over the configured limit are refused before they are read.
* Production mode refuses to start with a weak secret, no database, a non-https public URL or missing legal details.

## Data

Migrations: `0001` platform, `0002` multi-category, `0003` account security, AI recommendations, billing, audit log.
Uploaded models and logos live in `TRYON_STORAGE_DIR/<tenant>/…`; back it up together with the database.
