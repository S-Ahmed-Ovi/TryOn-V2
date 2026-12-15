# Testing report — TryOn 3.0.0

## Run for this release (build machine: Linux, Python 3.13, Node 22, PostgreSQL 16, Chromium)

| Check | Result |
|---|---|
| `pytest` (everything that could run here) | **96 passed**, 39 skipped (below) |
| JavaScript engine tests (`node --test tests/js/*.test.mjs`) | **22 passed** (4 adapters, placement maths, renderer, demo models of all 4 categories) |
| Browser: merchant dashboard (Playwright, mocked API) | **8 passed**: sign-in with the 4-category 3D showcase, sign-up with "What do you sell?", password reset page, AI & billing, 3D creator, settings, admin, analytics funnel, placement editors |
| Browser: SDK + widget against the contract server (real tracking) | **12 passed**, including AI recommendations after a photo try-on |
| Content-Security-Policy | landing, dashboard, privacy and a widget session loaded in Chromium with the production CSP: **no violations** |
| Migrations 0001 → 0003 on PostgreSQL 16 | applied cleanly; 0003 downgrade + re-upgrade clean |
| `tools/check_schema.py` (models vs database) | **19 tables, 0 mismatches** |
| Row-level security on the new tables | the `tryon_tenant` role sees only its own `ai_usage` rows; the usage upsert adds correctly |
| `ruff` (pyflakes rules) on `src`, `tests`, `scripts`, `tools`, `migrations` | clean |

New unit tests: multi-category recommendation engine (`test_rules_and_engine.py`), AI providers with the HTTP call
replaced, pricing, invoices and payment gateway gating (`test_ai_and_billing.py`), password rules, reset links, token
versions, log masking (`test_security.py`).

## Skipped here — run these on your machine before going live

The build machine could not install FastAPI, SQLAlchemy and psycopg, so these were **written but not executed**:

| Test file | Needs | Covers |
|---|---|---|
| `tests/test_api.py` | FastAPI | health/readiness, security headers + CSP, request IDs, CORS, body limit, legal pages, production refusal, docs hidden, live tracking loop |
| `tests/test_saas_integration.py`, `tests/test_multicategory_integration.py` | FastAPI + PostgreSQL | the existing platform flows (updated for the demo sunglasses and the new password rules) |
| `tests/test_production_integration.py` | FastAPI + PostgreSQL | sign-up rules, email confirmation, lock-out, password change / sign out everywhere, reset link used once, AI opt-in + metering + cap, conversion funnel, invoices, forged gateway return |

```bat
rem Windows, in the project folder, after install.bat:
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest tests\test_api.py

rem with a scratch database migrated to head:
set TRYON_TEST_DATABASE_URL=postgresql+psycopg://postgres:PASSWORD@localhost:5432/tryon_test
set TRYON_DATABASE_URL=%TRYON_TEST_DATABASE_URL%
.venv\Scripts\python -m alembic upgrade head
.venv\Scripts\python -m pytest
```

## Not testable without real accounts

* bKash, SSLCommerz and Stripe: the code follows each gateway's documented sandbox flow, and starting a payment for an
  unconfigured gateway is refused (tested). Test each one with its **sandbox** keys before using live keys.
* Claude / OpenAI / Gemini: the request formats follow each provider's current API; parsing, filtering and fallback are
  tested with a fake call. Use the admin page's *Test* button after setting `TRYON_AI_API_KEY`, and check the model name.
* SMTP: use the forgot-password page once with your SMTP settings.
* Real phones: try each category on a low-end Android phone and an iPhone over HTTPS (camera permission, frame rate).
