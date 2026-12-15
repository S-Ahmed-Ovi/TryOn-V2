# Deployment guide (TryOn 3.1)

TryOn is two Python processes (FastAPI + Uvicorn) behind nginx, a PostgreSQL database and a folder for uploaded models.
No GPU, no Docker, no Redis or other services.

| Process | Port | Does | Start command |
|---|---|---|---|
| **API** (`tryon-api`) | 8000 | landing page, dashboards, SDK and widget API, photos, everything else | `uvicorn tryon.main:app` |
| **Tracking** (`tryon-tracking`) | 8001 | only the live camera's WebSocket (`/api/v1/widget/track`) when the server tracks | `uvicorn tryon.tracking_main:app` |
| nginx | 443 | TLS, static files from disk, 3D model files (X-Accel), compression, per-visitor limits, routes the WebSocket to 8001 | |

Small installations can skip the tracking process: the API process still serves the WebSocket itself (as in 3.0).

## 1. Sizing

See `docs/PERFORMANCE.md` for the capacity model. In short (measured on one 2.3 GHz vCPU):

* Face tracking on the server costs **~10.6 ms of CPU per frame = ~0.16 vCPU per live camera** at 15 frames/s, plus
  ~30 MB of memory per camera. Body tracking (clothing) is **not measured yet**; assume ~2.5x.
* With **browser tracking** on (`TRYON_BROWSER_TRACKING=true`, section 7) a live camera costs the server nothing; the
  server only tracks for devices that cannot.
* Everything else (SDK, widget, photos, dashboards) fits in about 1 vCPU at 20 stores x 2,000 shoppers a day.

On an 8-core server shared with other projects: give the tracking process at most 3 cores (`CPUQuota=300%` below) and
`TRYON_MAX_LIVE=12`, and the API process the rest it needs.

## 2. Install and configure

```bash
sudo adduser --system --group --home /srv/tryon tryon        # once; the code lives in /srv/tryon (git clone)
cd /srv/tryon
python3.12 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python scripts/fetch_models.py full                # body tracking for clothing
cp env.example .env && chmod 600 .env                        # then edit it (below)
.venv/bin/python scripts/create_database.py && .venv/bin/python -m alembic upgrade head
.venv/bin/python -m tryon rollups                            # builds the analytics rollups (fast on a new database)
.venv/bin/python -m tryon doctor
```

`TRYON_ENV=production` makes TryOn **refuse to start** while a required setting is missing or unsafe, and lists them all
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
| `TRYON_STORAGE_DIR` | a persistent folder (uploaded models, logos), e.g. `/srv/tryon/storage` |
| `TRYON_AI_PROVIDER`, `TRYON_AI_API_KEY`, `TRYON_AI_MODEL` | optional: `claude`, `openai` or `gemini` for AI-written reasons |
| `TRYON_AI_PRICE_PER_1000`, `TRYON_AI_FREE_PER_MONTH`, `TRYON_BILLING_CURRENCY` | what merchants pay for AI recommendations |
| `TRYON_BKASH_*`, `TRYON_SSLCOMMERZ_*`, `TRYON_STRIPE_*` | optional online payment (each gateway stays off until set) |
| `TRYON_REQUIRE_STORE_APPROVAL` | `true` (default): new stores wait for a platform admin's approval before the try-on works. TryOn sends no email. |

New in 3.1 (all optional; the defaults are safe):

| Variable | Default | Production suggestion |
|---|---|---|
| `TRYON_REPORT_TIMEZONE` | `UTC` | `Asia/Dhaka`: a reporting day starts at midnight there |
| `TRYON_RAW_EVENT_DAYS` | 90 (or `TRYON_DATA_RETENTION_DAYS` if that is set) | `90`. Raw rows are only deleted once their days are rolled up |
| `TRYON_ROLLUP_DAYS` | 730 | 730 |
| `TRYON_BROWSER_TRACKING` | `false` | `true` once you have tried it on your phones (section 7); per store in the admin console |
| `TRYON_MAX_LIVE` | 4 | `12` on the tracking process (per process) |
| `TRYON_LIVE_STORE_SHARE` | 50 | 50: no store holds more than half the server's live cameras |
| `TRYON_LIVE_WAIT_SECONDS` | 20 | 20: how long a shopper waits in line for a live camera |
| `TRYON_TRACKING_URL` | empty | `http://127.0.0.1:8001` (the admin console shows the tracking process) |
| `TRYON_STORE_RPS` | 60 | 60 requests/s per store, bursts of 5x (per store in the admin console) |
| `TRYON_DB_POOL`, `TRYON_DB_OVERFLOW`, `TRYON_THREADS` | 15, 10, 40 | keep; see section 8 |
| `TRYON_DB_STATEMENT_TIMEOUT_MS` | 5000 | 5000 |
| `TRYON_EVENT_QUEUE` | 10000 | 10000 |
| `TRYON_GZIP` | `true` | `false` behind the nginx below (nginx compresses) |
| `TRYON_X_ACCEL` | `false` | `true` behind the nginx below (nginx sends the model files) |

Read the generated `/privacy` and `/terms` pages and have them checked for your jurisdiction before launch.

## 3. The two services (systemd)

`/etc/systemd/system/tryon-api.service`

```ini
[Unit]
Description=TryOn API
After=network.target postgresql.service

[Service]
User=tryon
WorkingDirectory=/srv/tryon
ExecStart=/srv/tryon/.venv/bin/python -m uvicorn tryon.main:app --app-dir src --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1 --timeout-graceful-shutdown 20
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

`/etc/systemd/system/tryon-tracking.service`

```ini
[Unit]
Description=TryOn live-camera tracking
After=network.target postgresql.service

[Service]
User=tryon
WorkingDirectory=/srv/tryon
Environment=TRYON_MAX_LIVE=12
ExecStart=/srv/tryon/.venv/bin/python -m uvicorn tryon.tracking_main:app --app-dir src --host 127.0.0.1 --port 8001 --proxy-headers --forwarded-allow-ips 127.0.0.1 --timeout-graceful-shutdown 10
Restart=always
RestartSec=3
# keep the other projects on this server responsive however many cameras run
CPUQuota=300%
Nice=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now tryon-api tryon-tracking
sudo systemctl status tryon-api tryon-tracking
journalctl -u tryon-api -f                 # logs
```

Both processes read the same `.env`. One worker each: the rate limits, the live-camera slots and the event queue are per
process by design (no shared service needed). If you already run TryOn under another service name, keep it as the API
service and only add `tryon-tracking`.

## 4. nginx

The camera needs HTTPS on the store page and on TryOn. nginx serves our static files and the 3D model files itself, so
Python only answers API calls. Three files; replace `/srv/tryon` and the server name with yours.

`/etc/nginx/conf.d/tryon-http.conf` (http level: limits, cache rules, upstreams)

```nginx
# /etc/nginx/conf.d/tryon-http.conf  - http-level settings for TryOn (zones, cache map, compression)
limit_req_zone $binary_remote_addr zone=tryon_public:10m rate=30r/s;
limit_req_zone $binary_remote_addr zone=tryon_widget:10m rate=60r/s;

map $uri $tryon_cache {
    ~^/static/vendor/                             "public, max-age=31536000, immutable";
    ~*\.woff2?$                                   "public, max-age=31536000, immutable";
    ~*\.(webp|jpe?g|png|gif|svg|ico|glb|avif)$    "public, max-age=604800, stale-while-revalidate=86400";
    default                                       "no-cache";
}

upstream tryon_api      { server 127.0.0.1:8000; keepalive 32; }
upstream tryon_tracking { server 127.0.0.1:8001; }
```

`/etc/nginx/tryon-proxy.conf`

```nginx
# /etc/nginx/tryon-proxy.conf  - shared by the TryOn locations above
proxy_http_version 1.1;
proxy_set_header Connection "";
proxy_set_header Host $host;
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_read_timeout 120s;
```

`/etc/nginx/sites-available/tryon`

```nginx
# /etc/nginx/sites-available/tryon  (then: ln -s ../sites-available/tryon /etc/nginx/sites-enabled/)
server {
    server_name tryon.yourdomain.com;
    # listen 443 ssl; ssl_certificate ...;   <- certbot adds these lines
    client_max_body_size 64m;

    gzip on;
    gzip_comp_level 5;
    gzip_min_length 1024;
    gzip_proxied any;
    gzip_vary on;
    gzip_types text/css text/plain application/javascript text/javascript application/json image/svg+xml application/wasm model/gltf-binary;

    limit_req_status 429;

    # our own files straight from disk (no Python): code revalidates (ETag), fonts and /vendor/ for a year, pictures a week
    location /static/ {
        root /srv/tryon/src/tryon/web;
        etag on;
        types { text/html html; text/css css; application/javascript js mjs; application/json json; application/wasm wasm;
                image/svg+xml svg; image/webp webp; image/jpeg jpg jpeg; image/png png; image/x-icon ico; font/woff woff;
                font/woff2 woff2; model/gltf-binary glb; application/octet-stream task; }
        add_header Cache-Control $tryon_cache always;
        add_header X-Content-Type-Options nosniff always;
    }
    location /demo-models/ {
        alias /srv/tryon/data/demo_models/;
        etag on;
        types { model/gltf-binary glb; application/json json; }
        add_header Cache-Control $tryon_cache always;
        add_header X-Content-Type-Options nosniff always;
    }

    # merchants' 3D models: TryOn checks the signed address, then nginx sends the file (TRYON_X_ACCEL=true)
    location /_tryon_storage/ {
        internal;
        alias /srv/tryon/storage/;
        types { model/gltf-binary glb; image/webp webp; }
        default_type application/octet-stream;
    }

    # the live camera's WebSocket -> the tracking process
    location = /api/v1/widget/track {
        proxy_pass http://tryon_tracking;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }

    # shopper-facing API: a per-visitor ceiling in front of TryOn's own per-key and per-store limits
    location /api/v1/public/ {
        limit_req zone=tryon_public burst=120 nodelay;
        proxy_pass http://tryon_api;
        include /etc/nginx/tryon-proxy.conf;
    }
    location /api/v1/widget/ {
        limit_req zone=tryon_widget burst=240 nodelay;
        proxy_pass http://tryon_api;
        include /etc/nginx/tryon-proxy.conf;
    }
    location / {
        proxy_pass http://tryon_api;
        include /etc/nginx/tryon-proxy.conf;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/tryon /etc/nginx/sites-enabled/tryon
sudo certbot --nginx -d tryon.yourdomain.com          # adds the TLS lines
sudo nginx -t && sudo systemctl reload nginx
```

Notes:

* `.mjs` is listed in `types` because the default `mime.types` of nginx 1.24 does not know it, and browsers refuse to run a
  JavaScript module served as `application/octet-stream`.
* The `/_tryon_storage/` location is `internal`: it cannot be opened from outside. TryOn checks the model's signed address
  (store, model, file version, about two weeks of validity) and answers with `X-Accel-Redirect`; nginx then sends the
  file with TryOn's `Cache-Control`. Set `TRYON_X_ACCEL=true` only together with this location.
* Code (`.js`, `.css`) is revalidated on every page load (`no-cache` + `ETag`, a 304 is a few hundred bytes), so a
  `git pull` reaches every shopper and merchant at once, without version numbers in the file names. Folders that carry a
  version (`/static/vendor/<library>-<version>/`) and fonts are cached for a year; pictures and demo models for a week.
* The per-visitor limits (`limit_req`) are deliberately generous: many mobile shoppers in Bangladesh share one public IP
  (carrier NAT). TryOn's own limits are per store key, per widget session and per store (`TRYON_STORE_RPS`).
* Brotli is optional: with `libnginx-mod-http-brotli-filter` installed, add `brotli on; brotli_types` with the same types
  as `gzip_types`.

## 5. Database

* The migrations create a `tryon_tenant` role and row-level-security policies. The application user must be allowed to
  `SET ROLE tryon_tenant`; the migration grants it. If your managed PostgreSQL forbids creating roles, TryOn logs
  "row-level security off" and keeps application-level isolation (every query is filtered by merchant).
* Connections: the API process uses at most `TRYON_DB_POOL + TRYON_DB_OVERFLOW` (25), the tracking process 4, maintenance
  1. Check `max_connections` (default 100) if other projects share this PostgreSQL.
* Each web request's SQL statement is cancelled after `TRYON_DB_STATEMENT_TIMEOUT_MS` (5 s); maintenance and migrations
  have no limit. No request holds a connection while it waits for MediaPipe, an AI provider or a store's website.
* Back up `tryon_db` and `TRYON_STORAGE_DIR` together. A model's file path is stored in the database.

## 6. Scheduled jobs

| When | Command | Why |
|---|---|---|
| daily (e.g. 03:30) | `.venv/bin/python -m tryon maintenance` | rolls up yesterday's analytics, deletes raw events older than `TRYON_RAW_EVENT_DAYS` (only days that are rolled up), old rollups and stale temporary uploads |
| 1st of each month | `.venv/bin/python -m tryon invoices` | makes last month's AI-recommendation invoices (safe to run twice) |

```cron
# crontab -u tryon -e
30 3 * * *  cd /srv/tryon && .venv/bin/python -m tryon maintenance >> /srv/tryon/maintenance.log 2>&1
15 4 1 * *  cd /srv/tryon && .venv/bin/python -m tryon invoices    >> /srv/tryon/maintenance.log 2>&1
```

## 7. Live camera: browser or server

* **Browser tracking** (3.1): the shopper's browser runs MediaPipe itself (files served from our own origin, about 8 MB
  once, then cached; GPU when available). Nothing is uploaded; the server does nothing. The widget falls back to the server
  when the device cannot (no WebAssembly, the files fail to load).
* **Server tracking** (3.0 and the fallback): frames go to the tracking process. At most `TRYON_MAX_LIVE` cameras per process,
  at most `TRYON_LIVE_STORE_SHARE` % per store; a shopper who finds no free slot waits in line up to
  `TRYON_LIVE_WAIT_SECONDS` and sees their place ("2 ahead of you"), then "busy, use a photo".
* Switch browser tracking on for one store first (admin console, or `INSERT INTO store_limits (tenant_id, browser_tracking)
  VALUES (<id>, 'on')`), try it on a few real phones, then set `TRYON_BROWSER_TRACKING=true` for everyone.

## 7a. Upgrading, rolling back, passwords (3.2)

From the TryOn folder on the server:

```bash
bash deploy/upgrade.sh            # backup (code, database, storage, .env) -> git pull -> install -> migrate -> restart -> check
bash deploy/rollback.sh           # back to the code before the last upgrade (the database stays; migrations are additive)
bash deploy/rollback.sh --restore-database      # also restore the database dump of that upgrade (loses newer data)
bash deploy/reset_password.sh                   # list the accounts
bash deploy/reset_password.sh you@example.com   # a new random password, printed once
```

Settings for the scripts (optional): `TRYON_SERVICE=tryon-api TRYON_TRACKING_SERVICE=tryon-tracking TRYON_RUN_AS=tryon
TRYON_BACKUP_DIR=~/tryon-backups`. Backups go to `~/tryon-backups/<date-time>/`.

## 8. Monitoring and the two dashboards

* Everyone signs in at `https://<your domain>/app` (3.2.1: one sign-in page). **Platform administrators** land in the admin
  console (`/admin`, merchants never download its code); a store's team lands in its workspace. Make the first administrator with `scripts/create_admin.py`, or mark an
  existing user: `UPDATE users SET is_platform_admin = true WHERE email = '...'`. Administrators also see a
  "Platform admin" link in `/app`.
* 3.2: **Server setup** in the console lists what is set up and the exact `.env` line for what is missing; **Create a
  store** makes a merchant account for someone (temporary password shown once); **Set password** helps someone who is
  locked out; **Plan catalogue** edits the plans the landing page shows; **Messages to stores** puts a banner in every
  merchant's workspace; **Contact requests** lists what visitors sent from the landing page.
* Everyday administration happens in the console: suspend or reactivate a store (with a reason the store sees), change a
  store's limits (shopper sessions per month, live-camera minutes, requests per second, browser tracking, AI cap), sign a
  store or user out everywhere, make a password reset link or set a new password (TryOn sends no email), and **View as store** (read-only,
  30 minutes) to see exactly what a merchant sees. Everything is written to the **Security log** page.
* Optional: allow `/admin` and `/api/v1/admin/` only from your own addresses in nginx (`allow 203.0.113.7; deny all;` in
  a `location ^~ /api/v1/admin/` and a `location = /admin` block that include `tryon-proxy.conf`). The server checks the
  administrator flag on every request either way.
* The landing page (`/`) may compile WebAssembly (`'wasm-unsafe-eval'` in its CSP) for its optional camera demo; the
  camera is tracked in the visitor's browser and nothing is sent to the server. Its 3D viewer files are
  `static/vendor/three-0.170.0/` and `data/demo_models/web/` (served by the `/static/` and `/demo-models/` locations).

* `GET /healthz`: the process answers. `GET /readyz`: database and face model ready (503 otherwise).
  The tracking process: `GET http://127.0.0.1:8001/healthz` and `/internal/status` (only from the server itself).
* The admin console's **System** page (`GET /api/v1/admin/system`): live cameras per store, waiting shoppers, models,
  database size and pool, API p50/p95/p99 and error rate for the last hour (per group: shopper, dashboard, admin), CPU and
  memory, storage, the event queue (queued / dropped / failed), caches.
* Every response has an `X-Request-ID`; error bodies include it, and JSON logs carry it.
* Threads and connections: `TRYON_THREADS` (40) worker threads share `TRYON_DB_POOL + TRYON_DB_OVERFLOW` (25) connections.
  A request holds a connection only for its few queries, so 25 is enough; if the System page shows the pool always full,
  raise `TRYON_DB_POOL`.

## 9. Upgrading from 3.0.x to 3.1.0

1. Back up the database and `storage/`.
2. `git pull` (after uploading the release to GitHub), then `.venv/bin/pip install -e .` (no new packages on Linux; on
   Windows it adds `tzdata`).
3. `.venv/bin/python -m alembic upgrade head` (adds **0004**: three tables, a few columns with defaults, and four indexes
   built with `CREATE INDEX CONCURRENTLY`: the site keeps running; on tens of millions of events this takes minutes).
4. `.venv/bin/python -m tryon rollups` once (rolls up the history; dashboards would otherwise build missing days 62 at a time).
5. Add the 3.1 settings to `.env` (section 2): at least `TRYON_REPORT_TIMEZONE=Asia/Dhaka`, `TRYON_RAW_EVENT_DAYS=90`,
   `TRYON_TRACKING_URL=http://127.0.0.1:8001`; `TRYON_GZIP=false` and `TRYON_X_ACCEL=true` once nginx is set up.
6. Add the tracking service (section 3) and the nginx files (section 4); `sudo nginx -t && sudo systemctl reload nginx`.
7. `sudo systemctl restart tryon-api tryon-tracking`, then `.venv/bin/python -m tryon doctor`.
8. Replace the old daily job with the one in section 6.
9. Open `/admin` as a platform administrator (section 8) and check Overview, Stores and System; open `/app` as a merchant.

**Rollback:** check out the previous commit (`git checkout <3.0.3 commit> -- .` or `git revert`), `pip install -e .`,
restart the API service and stop `tryon-tracking`. Leave the database at 0004: it only added things, and 3.0.3 runs on it
unchanged (tested). Remove the `location = /api/v1/widget/track` block from nginx (the API process serves the WebSocket
again) and set `TRYON_X_ACCEL=false` (3.0.3 ignores it anyway).

## 10. Checklist

- [ ] HTTPS everywhere; the three nginx files in place; `nginx -t` OK
- [ ] `TRYON_ENV=production` and `python -m tryon doctor` all OK (database, migration 0004, models, tracking process)
- [ ] `alembic upgrade head` run after each release (3.1 adds **0004**), `python -m tryon rollups` once after 0004
- [ ] `.env` readable only by the service user and not in version control
- [ ] a platform admin created (`scripts/create_admin.py`)
- [ ] privacy policy and terms reviewed
- [ ] scheduled jobs installed (section 6)
- [ ] merchants' allowed domains are their production origins
- [ ] backups of database + storage, and a restore tested once
