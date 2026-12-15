# TryOn — multi-category virtual try-on platform

TryOn is a multi-tenant SaaS that lets any online store add **virtual try-on for sunglasses, caps & hats, earrings and
dresses / clothing** with one script tag. Merchants manage products, 3D models, placement, widget look, analytics and
optional **AI recommendations** in a dashboard. Stores pass product IDs to a small JavaScript SDK; TryOn handles camera,
tracking and rendering. **No GPU anywhere**: tracking (MediaPipe) runs on the server's CPU, 3D drawing uses a software
renderer in the browser.

| Start here | |
|---|---|
| What changed (3.2: image try-on, setup in one click; 3.2.1: one sign-in, store approval, no email) | [CHANGELOG.md](CHANGELOG.md) |
| Set it up on Windows | **`setup.bat`** (one click: packages, `.env`, a Docker database, tables, first admin → `FIRST-LOGIN.txt`), then **`start.bat`**. Without Docker: [docs/LOCAL_SETUP.md](docs/LOCAL_SETUP.md) |
| Locked out? | `reset_password.bat EMAIL` (server: `bash deploy/reset_password.sh EMAIL`) |
| Put it on a server | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md); upgrades: `bash deploy/upgrade.sh`, back: `bash deploy/rollback.sh` |
| Image try-on (no 3D model) | [docs/IMAGE_TRYON.md](docs/IMAGE_TRYON.md) |
| Integrate a store | [docs/integration/README.md](docs/integration/README.md): SDK, API, product/asset/placement formats, events |
| AI recommendations and billing | [docs/AI_AND_BILLING.md](docs/AI_AND_BILLING.md) |
| What is tested, and how | [docs/TESTING_REPORT.md](docs/TESTING_REPORT.md) |

```html
<script src="https://tryon.example.com/sdk/v2/tryon.js" data-public-key="pk_test_..." defer></script>
<button data-tryon-product-id="CAP-001">Try it on</button>
```

## Architecture

```
 store page (any origin)            TryOn server (FastAPI, one process)                     PostgreSQL (tryon_db)
 ─────────────────────────          ─────────────────────────────────────────────           ─────────────────────
 SDK 2  /sdk/v2/tryon.js  ──public key + Origin──►  /api/v1/public   resolve · config · sessions ·   merchants, keys, domains
   └─ modal (closed shadow DOM)                                      events (add_to_cart, purchase)  products, categories
        └─ <iframe> /widget ◄── session token ──►   /api/v1/widget  bootstrap · analyze ·           assets, tracking_configs
             rendering engine (browser, CPU)                         recommendations · events        tryon_sessions, events
               adapters: sunglasses · headwear      WS /api/v1/widget/track  face | pose ─► MediaPipe ai_usage, invoices,
                         earrings · clothing        /api/v1/dashboard · /billing · /admin (/app)    payments, audit_log
                                                    AI provider (optional): Claude · OpenAI · Gemini row-level security
```

* **Categories** are data (`src/tryon/platform/categories.py`): tracker (face/pose), adapter, anchors, model slots, sizes
  and honest quality labels (sunglasses and hats are *tracked*, earrings and clothing are *estimated*).
* **Tracking configuration** (`tryon.tracking/1`) per product places any model on its anchor. It is suggested on upload
  and tuned in the dashboard with a live preview on a reference head or body.
* **Demo library** (`data/demo_models/`): two sunglasses, a cap, a bucket hat, two pairs of earrings, a dress and two tops,
  so every category can be tried before a merchant has its own models.
* **AI recommendations** (opt-in, billed): after a try-on, the widget suggests the merchant's other products that suit the
  shopper's face shape or proportions. Ranking: `src/tryon/recommend/engine.py`. Optional AI-written reasons:
  `src/tryon/ai/providers.py`. Usage and invoices: `src/tryon/billing/`, `src/tryon/saas/billing_service.py`.

## Addresses

| Address | What it is |
|---|---|
| `/` | Landing page |
| `/app` | Merchant workspace (sign in, register, password reset) |
| `/admin` | Platform admin console (platform administrators only) |
| `/widget?s=...` | Hosted try-on widget (opened by the SDK inside an iframe) |
| `/sdk/v2/tryon.js` | The JavaScript SDK (`/sdk/loader.js` is SDK 1.x, kept) |
| `/privacy`, `/terms` | Legal pages, filled from `TRYON_OPERATOR_NAME` / `TRYON_CONTACT_*` |
| `/healthz`, `/readyz` | Liveness and readiness (for the reverse proxy or a monitor) |
| `/api/docs` | Interactive API documentation (development only) |

## Dashboard

Overview · Products · 3D assets · **3D creator** (under construction) · Widget · Website integration · Analytics (with the
try-on → cart → purchase funnel) · **AI & billing** · Settings (store, what you sell, password, sign out everywhere) ·
Platform admin (merchants, AI usage, invoices, gateway and provider status, password-reset links, security log).

## Quick start (Windows, no Docker)

Python 3.10 – 3.12 and PostgreSQL 14+.

```bat
install.bat                         & rem virtual environment + packages
copy .env.example .env              & rem then set TRYON_DATABASE_URL and TRYON_SECRET_KEY
setup_database.bat                  & rem creates tryon_db and runs the migrations (alembic upgrade head)
fetch_models.bat                    & rem optional: body tracking for clothing
create_admin.bat                    & rem a platform administrator account
run.bat                             & rem http://localhost:8000
```

## Commands

| Command | What it does |
|---|---|
| `python -m tryon run` | start the server |
| `python -m tryon doctor` | check the installation, the configuration (production problems listed) and the database |
| `python -m tryon invoices [YYYY-MM]` | make the AI-recommendation invoices for a month that ended (safe to run again) |
| `python -m tryon maintenance` | delete analytics older than `TRYON_DATA_RETENTION_DAYS` and stale temporary uploads (daily) |
| `python -m tryon analyze photo.jpg` | face shape of a photo, from the terminal |
| `python -m tryon models3d demo-categories` | rebuild the procedural demo hats, earrings and garments |
| `alembic upgrade head` | apply database migrations (0001 → 0003) |
| `test.bat` / `pytest` | run the tests |

## Configuration

Everything is in `.env` (see `.env.example`, every line is documented). The essentials:

| Variable | |
|---|---|
| `TRYON_ENV` | `production` makes TryOn refuse to start with an unsafe secret, no database, a non-https public URL or missing legal details |
| `TRYON_SECRET_KEY` | 32+ random characters |
| `TRYON_DATABASE_URL`, `TRYON_PUBLIC_URL`, `TRYON_STORAGE_DIR` | database, public https address, merchants' files |
| `TRYON_OPERATOR_NAME`, `TRYON_CONTACT_EMAIL`, `TRYON_CONTACT_ADDRESS` | shown in the privacy policy and terms |
| `TRYON_AI_PROVIDER`, `TRYON_AI_API_KEY`, `TRYON_AI_MODEL` | `none`, `claude`, `openai` or `gemini` |
| `TRYON_AI_PRICE_PER_1000`, `TRYON_AI_FREE_PER_MONTH`, `TRYON_BILLING_CURRENCY` | AI recommendation pricing |
| `TRYON_BKASH_*`, `TRYON_SSLCOMMERZ_*`, `TRYON_STRIPE_*` | online payment; each gateway is off until its keys are set |
| `TRYON_SMTP_*` | password-reset and confirmation emails (without it, admins create reset links) |

## Project layout

```
data/demo_models/            demo 3D models of all four categories + manifest.json
migrations/                  Alembic revisions 0001 (platform), 0002 (multi-category), 0003 (security, AI, billing)
src/tryon/
  api/                       app factory (security headers, request IDs, limits), health, tracking loop
  ai/providers.py            Claude / OpenAI / Gemini explanations (standard library HTTP)
  billing/                   pricing.py (usage → amount), payments.py (bKash, SSLCommerz, Stripe, manual)
  recommend/                 engine.py (multi-category ranking), rules.py + resources/rules.json, faces.py
  saas/                      models, db (row-level security), auth, dashboard/, billing, admin, widget, public API
  platform/                  categories, tracking configuration, asset validation, rate limits, widget settings
  vision/                    MediaPipe face and body tracking (CPU)
  web/                       landing, dashboard, widget, SDK, CPU 3D renderer, rendering adapters
tests/                       unit, API, PostgreSQL integration, browser (Playwright) tests
```

## Privacy in one paragraph

Photos and camera frames are analysed in memory and discarded. Analytics events carry no images or personal details.
AI providers receive only a face-shape or proportion label and product names. Passwords are scrypt hashes, secret keys
SHA-256 hashes. Details: `/privacy` and [docs/AI_AND_BILLING.md](docs/AI_AND_BILLING.md).
