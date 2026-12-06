# Deployment guide

TryOn is one Python process (FastAPI + Uvicorn) plus a PostgreSQL database and a folder for uploaded models. It needs no
GPU, no Docker and no external services at runtime.

## 1. Server

* Linux or Windows Server, 2+ vCPU per ~4 simultaneous **live** camera sessions (face tracking costs ~10–20 ms of CPU
  per frame at 320 px, ~15 frames/s per session; body tracking costs more). Photos and the dashboard are light.
* Python 3.12, PostgreSQL 14+, ~1 GB disk plus uploaded models.

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e .     # (one Uvicorn worker: rate limits and live sessions are per process)
.venv/bin/python scripts/fetch_models.py full          # body tracking for clothing
cp .env.example .env                                   # then edit it (below)
.venv/bin/python scripts/create_database.py && .venv/bin/python -m alembic upgrade head
.venv/bin/python -m tryon doctor
.venv/bin/python -m uvicorn tryon.main:app --app-dir src --host 127.0.0.1 --port 8000 --proxy-headers
```

## 2. Configuration (`.env` or environment)

Set `TRYON_ENV=production`. TryOn then **refuses to start** while any of these is missing or unsafe, and lists them all
(`python -m tryon doctor` shows the same list without starting):

| Variable | Production value |
|---|---|
| `TRYON_ENV` | `production` (also hides `/api/docs` and `/api/openapi.json`) |
| `TRYON_SECRET_KEY` | 48+ random characters: `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Rotating it signs everyone out. |
| `TRYON_DATABASE_URL` | `postgresql+psycopg://tryon:…@db-host:5432/tryon_db` (a dedicated user that owns the tables) |
| `TRYON_PUBLIC_URL` | `https://tryon.yourdomain.com` (must be https) |
| `TRYON_OPERATOR_NAME`, `TRYON_CONTACT_EMAIL` (+ `TRYON_CONTACT_ADDRESS`) | your company and contact; shown in `/privacy` and `/terms` |
| `TRYON_TRUST_PROXY` | `true` behind nginx (client IPs for rate limits and the security log) |
| `TRYON_LOG_FORMAT` | `json` (one line per event, with `request_id`) |
| `TRYON_STORAGE_DIR` | a persistent folder (uploaded models, logos) |
| `TRYON_MAX_LIVE` | simultaneous live sessions this machine can serve (CPU-bound) |
| `TRYON_AI_PROVIDER`, `TRYON_AI_API_KEY`, `TRYON_AI_MODEL` | optional: `claude`, `openai` or `gemini` for AI-written reasons |
| `TRYON_AI_PRICE_PER_1000`, `TRYON_AI_FREE_PER_MONTH`, `TRYON_BILLING_CURRENCY` | what merchants pay for AI recommendations |
| `TRYON_BKASH_*`, `TRYON_SSLCOMMERZ_*`, `TRYON_STRIPE_*` | optional online payment (each gateway stays off until set; start with sandbox values) |
| `TRYON_SMTP_*` | optional: password-reset and confirmation emails |

Read the generated `/privacy` and `/terms` pages and have them checked for your jurisdiction before launch.

## 3. HTTPS and the reverse proxy

The live camera needs HTTPS on both the store page and TryOn. Put TryOn behind nginx, Caddy or IIS (ARR) with TLS.
Pass WebSockets through (`/api/v1/widget/track`), and allow request bodies up to the upload limit.

```nginx
server {
  server_name tryon.yourdomain.com;
  client_max_body_size 64m;
  location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_read_timeout 120s;
  }
}
```

## 4. Database

* The migrations create a `tryon_tenant` role and row-level-security policies. The application user must be allowed to
  `SET ROLE tryon_tenant`; the migration grants it. If your managed PostgreSQL forbids creating roles, TryOn logs
  "row-level security off" and keeps application-level isolation (every query is filtered by merchant).
* Back up `tryon_db` and `TRYON_STORAGE_DIR` together. A model's file path is stored in the database.

## 5. Scaling out

* Several Uvicorn workers or machines: keep `TRYON_STORAGE_DIR` on shared storage (or replace `LocalStorage` with an
  S3/R2 class of the same shape), and move rate limiting to the proxy or a shared store. The built-in limiter is per process.
* Live tracking is the CPU-heavy part. Scale it with more workers/machines behind a load balancer with WebSocket support.
* The SDK and widget files are static. Put a CDN in front of `/sdk/` and `/static/` if you like. The SDK finds its API from
  its own script URL, or from `data-base-url`.

## 6. Scheduled jobs

| When | Command | Why |
|---|---|---|
| daily | `.venv/bin/python -m tryon maintenance` | deletes analytics older than `TRYON_DATA_RETENTION_DAYS` and stale temporary uploads |
| 1st of each month | `.venv/bin/python -m tryon invoices` | makes last month's AI-recommendation invoices (safe to run twice) |

Platform admins can also make invoices and mark transfers as paid on the admin page.

## 7. Monitoring

* `GET /healthz`: the process answers. `GET /readyz`: database and face model ready (503 otherwise); use it for the proxy or
  an uptime monitor.
* Every response has an `X-Request-ID`; error bodies include it, and JSON logs carry it, so a merchant's error report can be
  matched to the log line.
* The admin page shows the AI provider (with a *Test* button), payment gateways and email status.

## 8. Checklist

- [ ] HTTPS everywhere; WebSockets proxied (`/api/v1/widget/track`); `client_max_body_size` ≥ the upload limit
- [ ] `TRYON_ENV=production` and `python -m tryon doctor` all OK (database, face model, pose model, production settings)
- [ ] `alembic upgrade head` run after each release (this release adds **0003**)
- [ ] `.env` readable only by the service user and not in version control
- [ ] a platform admin created (`scripts/create_admin.py`)
- [ ] privacy policy and terms reviewed
- [ ] scheduled jobs installed (section 6)
- [ ] merchants' allowed domains are their production origins
- [ ] backups of database + storage, and a restore tested once
