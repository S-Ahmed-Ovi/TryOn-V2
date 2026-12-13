# Load-test report, TryOn 3.1.0

This report covers the whole 3.1.0 release. `docs/PERFORMANCE.md` has the full method, the capacity model and the
EXPLAIN plans.

**Where it was measured.** A cloud workspace: 2 vCPU (Intel Xeon 2.3 GHz), 8 GB RAM, PostgreSQL 16, no GPU. The load
generator ran on the same machine. The production server (8 cores, 22 GB, shared with other projects) is larger.

**What was not measured.**

* Real phones. Browser tracking and the landing viewer were only measured in headless Chrome with software WebGL.
* The clothing (pose) model on the server. It is not in this workspace.

Everything below was measured unless it says *estimated*.

## 1. Shopper-facing API under load

The setup has 20 stores. Each simulated shopper does: SDK config, resolve, session, widget bootstrap, model download,
and events. Four live cameras stream at 15 frames/s.

| Peak of the capacity model: 4.6 new shoppers/s + 4 live cameras, 60 s | 3.0.3 | 3.1.0 |
|---|---|---|
| API p50 / **p95** / p99 | 18 / **105** / 166 ms | 11 / **31** / 42 ms |
| Requests | 2,710 | 1,614 |
| Model download p95 | 152 ms | 35 ms |
| Live frame round trip p95 | 60 ms | 30 ms |
| 5xx | 0 | 0 |

| Saturation: 50 shoppers back to back + 4 live cameras, 60 s | 3.0.3 | 3.1.0 |
|---|---|---|
| Try-ons completed | 578 | 904 (+56 %) |
| Tracked frames per camera per second | 5.8 | 12.9 |
| 5xx | 0 | 0 |

Target: shopper API p95 under 200 ms and no 5xx at peak. **Met: 31 ms, 0 errors.**

## 2. Database with 10 million events

The test data is 10,000,000 events and 1,250,000 sessions over 31 days, across 20 stores (`tools/loadtest/gen_events.py`).

### 2a. Queries

Source: `tools/loadtest/explain_queries.py`.

| Query | 3.0 | 3.1 |
|---|---|---|
| Analytics, 30 days | 2,757 ms | 35 ms |
| Analytics, 365 days | not measured | 44 ms |
| Overview session count | 59 ms | 4 ms |
| Shoppers list, newest 50 | n/a | 0.8 ms |
| Shopper detail | n/a | 0.6 ms |
| AI "also tried" | ~900 ms | 20 ms (cached 10 min) |

### 2b. Dashboard pages end to end

These timings include the HTTP layer, authentication, row-level security and JSON. They were measured on the store
with 500,000 events, with the report timezone set to Asia/Dhaka (`tools/loadtest/dashboard_timings.py`).

| Endpoint | first call | median (warm) | p95 |
|---|---|---|---|
| `/api/v1/dashboard/home` | 37 ms | 21.2 ms | 29.4 ms |
| `/api/v1/dashboard/shoppers?limit=25` | 12 ms | 10.7 ms | 11.6 ms |
| `/api/v1/dashboard/shoppers?limit=25&outcome=cart&device=mobile` | 14 ms | 10.6 ms | 11.7 ms |
| `/api/v1/dashboard/shoppers?limit=25&cursor=...` (next page) | 13 ms | 10.9 ms | 13.2 ms |
| `/api/v1/dashboard/shoppers/{id}` | 14 ms | 8.6 ms | 11.2 ms |
| `/api/v1/dashboard/analytics?days=30` | 53 ms | 44.4 ms | 55.8 ms |
| `/api/v1/dashboard/analytics?days=365` | 45 ms | 62.4 ms | 66.1 ms |
| `/api/v1/admin/console/overview` | 134 ms | 42.9 ms | 46.3 ms |
| `/api/v1/admin/console/stores?sort=sessions_30d&dir=desc` | 51 ms | 42.0 ms | 48.7 ms |
| `/api/v1/admin/console/stores/{id}` | 71 ms | 53.6 ms | 70.0 ms |
| `/api/v1/admin/console/search?q=load` | 17 ms | 11.3 ms | 12.5 ms |

Every dashboard call stays under 150 ms on 10 million events. The first call of a day can be slower than the rest.
On that call a dashboard builds any missing rollup days, which costs about 25 ms per store-day. In 3.1 a slow or
blocked build is logged and skipped instead of failing the page, and `tryon maintenance` builds the days later.

One run in this workspace hit the 5 s statement timeout during such a build, at the first request after midnight. It
could not be reproduced: the same build took 13 ms (EXPLAIN ANALYZE) on every later run. The most likely cause is
another connection holding the rows. That is why the build was made failure-tolerant (test:
`test_a_lazy_rollup_build_that_fails_does_not_break_the_page`).

## 3. Lighthouse (mobile, Lighthouse 12)

Lighthouse used its default mobile emulation (Moto G Power, slow 4G, 4x CPU slowdown) in headless Chrome. The pages
were served by nginx with gzip, as in `docs/DEPLOYMENT.md`. The "before" column is the 3.1 code before the two fixes
listed under the tables. The `/app` sign-in screen and its 3D showcase are the same as in 3.0.3, so that column also
stands for 3.0.3. For `/`, the "after" figures are the median of 2 runs (a third run failed with Lighthouse's
`NO_NAVSTART` trace error and was discarded).

| `/` (landing) | before | after |
|---|---|---|
| Performance | 83 | **99** |
| Accessibility / Best practices / SEO | 97 / 100 / 100 | **100 / 100 / 100** |
| First contentful paint | 1.6 s | 1.3 s |
| Largest contentful paint | 4.6 s | 2.0 s |
| Total blocking time | 0 ms | 0 ms |
| Layout shift | 0 | 0 |
| Page weight | 734 KB | 255 KB |

| `/app` (sign-in, the first screen of the workspace) | before | after |
|---|---|---|
| Performance | 44 | **92** |
| Accessibility / Best practices | 96 / 100 | **100 / 100** |
| SEO | 50 | 50: intentional, `/app` is `noindex` |
| Largest contentful paint | 8.6 s | 2.5 s |
| Total blocking time | 16,140 ms | 250 ms |
| Page weight | 1,370 KB | 214 KB |

**Fixes on `/`:**

* Responsive 480/840 px copies of the hero and category photos.
* The hero image is preloaded with `fetchpriority=high`.
* The tagline words are readable before they light up.

**Fix on `/app`:** the sign-in showcase drew the 3D model 25 times a second on the main thread. It now draws each
product once.

**Not measured with Lighthouse:** the pages behind sign-in (Home, Shoppers, the admin console). Their API times are in
section 2b. The smoke test opens all 10 workspace pages and all 7 console pages with 0 script errors.

## 4. Landing 3D demo budgets

These were measured in headless Chrome with software WebGL (llvmpipe).

| Budget | Result |
|---|---|
| Viewer bundle under 180 KB gzipped | 147 KB (`three-viewer.mjs`) |
| Each viewer GLB under 400 KB | largest 327 KB (`CAP-DEMO-01`) |
| three.js not loaded before the demo is near | confirmed (no request before scrolling) |
| Device pixel ratio capped at 2 | yes |
| Renders on demand, nothing while idle | no long task in 5 s idle; 19 ms per frame while turning (software GL) |
| No task over 50 ms after load | **not met on software GL**: switching product gave 60-145 ms tasks (GLB parse and first upload). This is expected to be lower on a phone GPU, but **not measured on a phone**. |
| Camera mode sends nothing to the server | confirmed (no WebSocket opened) |

## 5. Repeat it

```bash
python tools/loadtest/gen_events.py --database-url postgresql+psycopg://.../tryon_load --events 10000000
python tools/loadtest/explain_queries.py --database-url postgresql+psycopg://.../tryon_load --explain
python tools/loadtest/dashboard_timings.py --database-url postgresql+psycopg://.../tryon_load
python tools/loadtest/seed_stores.py --stores 20 --out keys.txt
python tools/loadtest/shoppers.py --api https://tryon-test.example --keys keys.txt --rate 4.6 --live 4 --seconds 60 --photo portrait.jpg
npx lighthouse@12 https://tryon-test.example/ --only-categories=performance,accessibility,best-practices,seo
```

Use test databases and a test server only.
