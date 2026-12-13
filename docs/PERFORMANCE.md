# Performance at merchants x shoppers scale (TryOn 3.1)

Everything here was measured in a cloud workspace with **2 vCPU (Intel Xeon 2.3 GHz), 8 GB RAM, PostgreSQL 16**, with
the load generator on the same machine. That is less than the production server (8 cores, 22 GB, shared with other
projects), so the production numbers will be at least this good for the same load. Lines marked *estimated* are
arithmetic, not measurements.

## 1. Capacity model (placeholder traffic: correct it with real numbers)

Assumptions: 20 stores x 2,000 shopper sessions a day; peak hour = 10x the average hour; 15 % of sessions use the live
camera for 60 s; 8 events per session.

| | Value | |
|---|---|---|
| Sessions | 40,000 a day; **4.6 new shoppers per second at peak** | estimated |
| Events | 320,000 a day; 37 per second at peak | estimated |
| Live cameras at once, peak | 42 on average, 57 at the 99th percentile | estimated |
| Server CPU per live face camera (15 frames/s) | **0.16 vCPU** (10.6 ms CPU per frame at 320x400) | measured |
| Memory per live face tracker | 30 MB | measured |
| Server CPU per live body camera (clothing) | about 2.5x face | **not measured** (pose model not available here) |
| Photo analysis | 29 ms CPU | measured |
| Raw events kept 90 days | ~29 M rows (~11 GB) instead of 126 M rows (~50 GB) at 395 days | estimated |

What the server must do at peak:

| | 3.0 (server tracks every live camera) | 3.1, browser tracking on (assume 20 % of devices fall back to the server) |
|---|---|---|
| Live cameras on the server | 42 avg / 57 p99 -> **8.3 vCPU** (face) to 11.4 vCPU (25 % clothing) | 8 avg / 14 p99 -> **1.3-2.2 vCPU** |
| API requests | ~64 per second | ~28 per second (events batched) |
| API + database CPU | about 1 vCPU | under 1 vCPU (measured below: 27 req/s p95 31 ms on 2 vCPU with 4 cameras) |

On the production server (8 cores, shared): browser tracking on, the tracking process capped at 3 cores
(`CPUQuota=300%`, `TRYON_MAX_LIVE=12`) and the API process using about one core covers the placeholder peak with room
for the other projects. Without browser tracking the placeholder peak needs ~9-12 cores for tracking alone.

Fallback share of 20 % is an assumption: the real share depends on your shoppers' phones. The admin console will show
the server-tracked cameras per store, so you can replace it with a measured value after the pilot.

## 2. Load test: 4 live cameras + shoppers (tools/loadtest/shoppers.py)

20 stores (tools/loadtest/seed_stores.py), each shopper does: SDK config, resolve, open session, widget bootstrap, model
download (real GLB, 1.3 MB), events. 4 live cameras stream a portrait at 15 frames/s to the tracking WebSocket.

**A. The capacity model's peak: 4.6 new shoppers per second (open loop) + 4 live cameras, 60 s**

| | 3.0.3 (one process, events one by one, Python sends models) | 3.1 (API + tracking process, nginx, X-Accel, batched events) |
|---|---|---|
| API requests | 2,710 | 1,614 (-40 %) |
| **API p50 / p95 / p99** | 18 / **105** / 166 ms | 11 / **31** / 42 ms |
| Model download p95 | 152 ms | 35 ms (nginx sends the file) |
| Live frame round trip p95 | 60 ms | 30 ms |
| 5xx errors | 0 | 0 |

Target "shopper-facing API p95 under 200 ms, zero 5xx at peak": **met** (31 ms) on 2 vCPU.

**B. Saturation: 50 shoppers back to back (no pause) + 4 live cameras, 60 s.** Here the 2 vCPU (load generator, API,
tracking, PostgreSQL) are full, so latency mostly measures the queue; what matters is how much gets done.

| | 3.0.3 | 3.1 |
|---|---|---|
| Try-ons completed | 578 | **904 (+56 %)** |
| HTTP requests per try-on | 10 | 6 |
| Live camera frames tracked | 5.8 per camera per second (p95 256 ms) | **12.9** per camera per second (p95 87 ms) |
| API p95 | 1.0 s | 1.6 s (with 56 % more try-ons in the same time) |
| 5xx errors | 0 | 0 |

In 3.0 the API and the cameras fought for the same process; in 3.1 a busy API no longer slows the cameras down.

## 3. Dashboard queries with 10 million events (tools/loadtest/gen_events.py, explain_queries.py)

10,000,000 events and 1,250,000 sessions over 31 days, 20 stores (the measured store has 500,000 events).

| Query | 3.0 | 3.1 |
|---|---|---|
| Analytics page, 30 days | **2,757 ms** (24 queries over raw rows) | **35 ms** (rollups + today live) |
| Analytics page, 365 days | not measured | 44 ms |
| Overview "sessions" count | 59 ms | 4 ms |
| Rollup build, one store-day | | 25 ms |
| First rollup build, 40 days of one store | | 0.7 s (once, by `tryon rollups` / maintenance) |
| Shoppers list, newest 50 | | 0.8 ms |
| Shoppers list, filter by category / search by SKU | | 0.4 / 0.6 ms |
| Shopper detail (events of one session) | | 0.6 ms |
| AI "also tried" (on the shopper's path when AI is on) | ~900 ms (scans every event) | 20 ms first call, cached 10 min |

Full EXPLAIN (ANALYZE, BUFFERS) of every 3.1 query: `docs/PERFORMANCE_EXPLAIN.txt`. All use an index:
`ix_tryon_sessions_tenant_time` (rollup build, Shoppers list), `ix_sessions_tenant_cat_time` (category filter),
`ix_sessions_tenant_sku_time` (SKU search, "also tried"), `ix_events_tenant_session` (detail, "also tried"),
`daily_rollups_pkey` (dashboard read, 0.5 ms for a month of a store).

## 4. Browser tracking (measured where possible)

| | |
|---|---|
| Same pose as the server for the same pixels | yaw 0.0 vs -0.1 deg, pitch -7.1 vs -7.2, roll equal, position within 0.04 cm (tests/e2e/test_browser_tracking_e2e.py) |
| Frames sent to the server | none (the test checks that no WebSocket opens) |
| Download for the shopper, once | 4.3 MB WebAssembly (gzip, nginx) + 3.6 MB face model; clothing 5-9 MB pose model |
| Per frame in headless Chrome on this 2-vCPU VM, no GPU (software WebGL) | ~45 ms CPU delegate, ~90 ms "GPU" (emulated) |
| **Mid-range phone** | **not measured**: no phone here. Please run the pilot (DEPLOYMENT.md section 7) and read the widget's tracking stats |

The widget tracks less often on a slow device (at most ~60 % of the time on tracking) instead of freezing the page.

## 5. How to repeat

```bash
# a TEST database (never production)
createdb tryon_load && TRYON_DATABASE_URL=postgresql+psycopg://.../tryon_load alembic upgrade head
python tools/loadtest/gen_events.py --database-url postgresql+psycopg://.../tryon_load --events 10000000
python tools/loadtest/explain_queries.py --database-url postgresql+psycopg://.../tryon_load --explain

# load test against a TEST server started with TRYON_TRUST_PROXY=true (each simulated shopper gets its own address)
python tools/loadtest/seed_stores.py --stores 20 --out keys.txt
python tools/loadtest/shoppers.py --api https://tryon-test.example --keys keys.txt --rate 4.6 --live 4 --seconds 60 --photo portrait.jpg
```
