# Changelog

## 3.2.1: one sign-in page, a separate admin console like OneChat, store approval, no email

* **One sign-in page for everyone.** A platform admin lands in the admin console (`/admin`); a store's team lands in its
  workspace (`/app`). A platform admin without a store gets an admin-console-only session: every store page answers
  403 `platform_session` and the browser goes back to `/admin`. Merchants never reach the console (as before).
* **Admins no longer own a store.** `scripts/create_admin.py` and `setup.bat` make the admin account only. Migration
  **0006** removes the empty "TryOn Platform" stores older versions made for admins (only when every member is an admin
  and the store has no products, models, sessions or events; anything with data is kept). The admin rail shows "Your
  store" only for an admin who really is a member of a store.
* **New stores wait for approval** (`TRYON_REQUIRE_STORE_APPROVAL=true`, the default). They can sign in and set
  everything up; their workspace shows "Waiting for approval", and the SDK answers 403 until a platform admin approves.
  Admin console: an approval queue on Stores (Approve / Don't approve with a reason the store sees), a banner and a
  count on Overview, a "Waiting" filter. Existing stores stay active. A store created by an admin is active at once.
* **Stores open in a side panel** (like OneChat's workspace drawer) with all actions; "Open as a page" still works.
* **No email anywhere.** Removed: the SMTP settings, the mailer, email confirmation, the "forgot password" email. Forgot
  a password: the page says to ask the TryOn administrator, who uses Users -> Set password or a reset link (valid 24 h),
  or `reset_password.bat` / `deploy/reset_password.sh` on the server. A new team member gets a temporary password,
  shown once to the owner.
* API: `/auth/login` and `/auth/me` return `home` (`/admin` or `/app`) and, for an admin session, `platform: true` with
  `tenant: null`; tenants have `status` `pending` / `rejected` besides `active` / `suspended`; `/console/stores/{id}/status`
  accepts `rejected`. Removed: `/auth/forgot`, `/auth/verify`, `/auth/verify/resend`.

## 3.2.0: image try-on, setup in one click, a fuller admin console and landing page

Everything from 3.1 stays and works as before. One migration (**0005**, additive: TryOn 3.1 still runs on it).

### Image try-on (new): products without a 3D model
* A product can be tried on with a **picture** instead of a 3D model: a PNG or WebP with a transparent background. A photo
  on a plain (white or one-colour) background works too: "Remove plain background" cuts it out in the browser first.
* The merchant marks where it sits: the bridge of the frames, the band of the cap, the hook of the earring (one earring;
  TryOn mirrors it to the other ear) and its real width in cm, or the shoulder and hip lines of a garment. A live preview
  on the reference head or body uses the same renderer as the widget.
* The picture is drawn as a flat card by the **same category adapters** as 3D models, so photo upload, the live camera,
  the size and height sliders and earring mirroring all work. Honest limit, shown in the dashboard: the card is flat, so a
  strongly turned head shows it edgewise. Pictures are drawn unlit (they keep their own colours).
* Per product **"Try-on uses"**: automatic (3D model if there is one, otherwise the picture), 3D only, or picture only.
  Both can be kept.
* Store feeds can send `overlay_image_url` (a .png or .webp on the store's own website); Synchronise imports it like
  `model_url`. A picture the merchant uploaded is never overwritten by the feed.
* Products list: "3D try-on ready" / "Image try-on ready" / "Needs a 3D model or image", with filters.
* Server: `saas/overlay.py` (checks, crop, WebP, placement → tracking configuration), `api/dashboard/overlay.py`.
  Browser: `js/image_model.js` (the card), `js/bgremove.js` (plain background cut-out), `saas/image_views.js` (editor).
  One small renderer change: materials may be `unlit` (`js/soft3d/engine.js`). Pictures are assets with
  `asset_type = 'image'` in the slot `image`, so they never replace or get replaced by a 3D model.
* Available on all plans.

### Setup and never locked out
* **`setup.bat`** (Windows, re-runnable): finds Python, installs packages, makes `.env` with a strong secret key, creates
  or reuses a Docker PostgreSQL container (it reads the password of an existing container), creates the database and
  tables, creates the first platform administrator with a random password written to `FIRST-LOGIN.txt`, runs the check.
  `setup.bat -NoDocker` uses the database in `.env`. **`start.bat`** starts the container and TryOn.
* **`reset_password.bat EMAIL`** / `bash deploy/reset_password.sh EMAIL` / `scripts/reset_password.py`: a new password
  for any account (random if none given), signs the account out everywhere, `--list` shows the accounts.
* Forgot password on your own computer: with no email set up (development, request from this computer) the sign-in page
  shows the reset link itself. Never in production or from another machine.
* Server: **`deploy/upgrade.sh`** (backup of code, database, storage and .env → git pull → install → migrate → restart →
  health check) and **`deploy/rollback.sh`** (back to the previous code; `--restore-database` also restores the dump).
* `tryon doctor` also checks migration 0005, that a platform administrator exists and that storage is writable.
* `install.bat` now finds `env.example` (it looked for `.env.example`).

### Admin console
* **Create a store** with its owner (temporary password shown once), **Set password** for any user (shown once).
* **Plan catalogue**: create, edit and delete plans (name, features, sessions, live minutes, requests per second, browser
  tracking, shown on the landing page or not, highlighted); **Apply a plan** to a store copies its limits.
* **Messages to stores**: a banner in every merchant's workspace (information or warning, optional end time).
* **Contact requests** from the landing page, with status and notes; the Overview shows how many are new.
* **Server setup**: what works, what is missing and the exact `.env` line for it (secrets never shown), database size and
  stored files.

### Merchant workspace
* A five-step guide on Home: add products, give them a 3D model or a picture, add the website address, paste the code,
  open the try-on once. Products by status ("Needs a model or image") are one click away.
* The image try-on panel on every product page; the platform's message banner.

### Landing page (English)
* "Two ways to show each product" (3D model or picture), the demo shows a sunglasses **picture** on the face and with
  the camera, **Plans** from the plan catalogue with "Contact us" buttons (no prices), a **Contact** form (stored for the
  admin console; a hidden field catches spam robots), new FAQ answers, and Plans / Contact in the menus.

### API
* Dashboard: `POST/DELETE /products/{id}/overlay`, `PUT /products/{id}/overlay/placement`, `GET /products/{id}/overlay/file`;
  products have `tryon_mode`, `tryon_kind` and `overlay`; `/products?ready=model|image`.
* Widget products have `kind` (`model` or `image`); image products' `model_url` ends in `#tryon-image=<width cm>`.
* Admin: `/console/stores` (POST), `/console/users/{id}/set-password`, `/console/stores/{id}/apply-plan`,
  `/console/plan-catalog`, `/console/announcements`, `/console/leads`, `/console/setup`. Public: `GET /api/v1/site/plans`,
  `POST /api/v1/site/contact`. `/auth/me` has `announcement`.

### Database (migration 0005)
`products.tryon_mode` (default `auto`), tables `plans` (with three starting plans), `announcements`, `contact_requests`.
The three new tables are platform data without `tenant_id`: only the platform's own connection reads them; the tenant role
has no access to them at all.

## 3.1.0: performance at scale, a separate admin console, the merchant workspace and the 3D landing demo

Measured results: `docs/PERFORMANCE.md` (step C) and `docs/LOADTEST_REPORT.md` (the whole release: API percentiles,
10 million events, dashboard timings, Lighthouse). One migration (**0004**) covers the whole release.

### Admin console (`/admin`), new
* A page of its own for platform administrators: Overview (what needs attention, live cameras, 30-day trend), Stores
  (search, filter, sort, paging) and a store page (usage, limits, keys, team, 30-day chart, recent audit), Users, Plans and
  usage, Billing, System (refreshes every 10 s), Security log (filters, paging) and a global search (press `/`).
* Actions open in-page dialogs and are written to the security log: suspend or reactivate a store (a reason is required
  to suspend and shown to the store), change a store's limits and AI cap, sign a store or a user out everywhere, make a
  password reset link.
* **View as store**, read-only: opens the merchant workspace as that store for 30 minutes; every change is refused by the
  server, the visit is audited, and a banner leads back to the console. Platform admins only (checked on every request).
* Merchants never download the console's code: `/admin` loads `static/saas/admin/` only after the server has confirmed an
  admin session; `/app` contains no reference to it. The old admin tab in `/app` is gone (an old link opens Home).

### Merchant workspace (`/app`), reorganised
* Navigation in groups (Workspace, Catalogue, Storefront, Account); pages are loaded when first opened, with a skeleton
  while they load. Admins see a "Platform admin" link.
* **Home**: today's shoppers, try-ons, add to cart, orders and live cameras compared with yesterday; the last 7 days;
  plan usage with a warning from 80 % (shoppers are never blocked by a plan limit); setup checklist; latest shoppers;
  store activity; products by category.
* **Shoppers** inbox: every try-on session, anonymous (no names, emails, addresses or pictures are stored); filters (date,
  category, device, photo or live, added to cart or bought, product), server paging (keyset, under 15 ms on 10 million
  events) and a detail panel with what happened, step by step.
* **Team**: add people (they receive a link to set their password), change roles, remove; the last owner is protected and
  a role change signs the person out of their old role.
* `confirm()` and `prompt()` replaced by in-page dialogs everywhere.
* Sign-in page: the 3D showcase draws each product once instead of 25 times a second (Lighthouse mobile on `/app`:
  performance 44 -> 92, total blocking time 16 s -> 0.25 s); form labels are tied to their fields (accessibility 96 -> 100).

### Landing page 3D demo
* Three modes: **3D viewer** (three.js r170, only `GLTFLoader` and `OrbitControls`, one prebuilt module of 147 KB gzipped
  in `static/vendor/three-0.170.0/`, built as described in its `BUILD.md`; loaded only when the demo comes near the
  screen), **On a face** (the existing try-on, now with size and height sliders) and **Your camera** (optional; tracked in
  the visitor's browser, nothing is sent to the server, no live-tracking connection).
* Lighter viewer copies of the demo models in `data/demo_models/web/` (all under 400 KB; quantised, see its README).
* Renders only when something changes, DPR at most 2, stops when off screen or in a background tab, frees GPU memory on
  every switch, keyboard controls (arrows, +/-, 0).
* The landing page may compile WebAssembly for the camera mode: `'wasm-unsafe-eval'` is now added on `/` as well as
  `/widget`; nothing else in the CSP changed (`script-src 'self'` + the one hash).
* Responsive hero and category photos (480/840 px copies) and a readable tagline: Lighthouse mobile on `/`: performance
  83 -> 99, LCP 4.6 s -> 2.0 s, page weight 734 KB -> 255 KB, accessibility 97 -> 100.

### Live camera
* **Browser tracking**: the live camera can be tracked in the shopper's own browser (MediaPipe for the web, served from our
  own origin, loaded only when the shopper starts the camera). Same models and the same pose JSON as the server, so the
  adapters are unchanged; checked against the server on the same pixels (within 0.1 degrees). No frame leaves the device
  and the server does no work. Off by default: `TRYON_BROWSER_TRACKING`, or per store (`store_limits.browser_tracking`).
  The server stays the fallback. Only the widget page may compile WebAssembly (`'wasm-unsafe-eval'` on `/widget` only).
* **Tracking process**: server-side tracking can run in its own process (`uvicorn tryon.tracking_main:app`, port 8001)
  behind nginx, so the API stays fast however many cameras run (12.9 instead of 5.8 tracked frames per camera per second
  under full load, measured).
* **Fair share and a waiting line**: no store holds more than `TRYON_LIVE_STORE_SHARE` % of the slots (at least one); a
  shopper who finds none free waits up to `TRYON_LIVE_WAIT_SECONDS` and sees their place in line. Camera minutes are
  counted per store (`live_usage`).
* A slow device tracks less often instead of freezing the page.

### Events and analytics
* The widget sends events in **batches** (`POST /api/v1/widget/events`, `sendBeacon` on close); the server queues them and
  one background thread writes each store's batch in one transaction (one multi-row INSERT instead of ~9 round trips per
  event). Bounded queue, oldest dropped and counted when full, flushed on shutdown.
* **Daily rollups** (`daily_rollups`): dashboards read them plus today computed live. Analytics page with 10 million events:
  2.8 s -> 35 ms. Same numbers as before (tested), except purchases after a try-on are counted per day.
* Raw events kept `TRYON_RAW_EVENT_DAYS` (90 unless `TRYON_DATA_RETENTION_DAYS` is set), rollups `TRYON_ROLLUP_DAYS`
  (730); `tryon maintenance` deletes raw rows only once their days are rolled up. New: `tryon rollups` (run once after
  upgrading), `TRYON_REPORT_TIMEZONE` (where a reporting day starts).
* Sessions record whether the shopper added to cart or bought (`added_to_cart`, `purchased`) and how the camera was
  tracked; indexes for the Shoppers inbox.
* "Photos analysed" and "top products" on the Analytics page now cover the chosen period (3.0: all time).

### Delivery and limits
* 3D model addresses are signed per store and model and stay the same for a week, so a browser downloads each model once;
  with `TRYON_X_ACCEL=true` nginx sends the file (`X-Accel-Redirect`). Old addresses still work.
* Static files: code revalidated with ETag on every load (a `git pull` reaches everyone at once), fonts and versioned vendor
  folders cached for a year, pictures for a week. Compression in the app (`TRYON_GZIP`) or in nginx.
* **Per-store request budget** (`TRYON_STORE_RPS`, per store in `store_limits`): one busy store cannot starve the others.
  The widget waits and retries once on 429 and then shows a friendly message.
* SDK calls: store key, allowed domains and limits are cached (30 s, cleared at once when they change), instead of 2-3
  database transactions per call.

### Database
* Pool, threads and a statement timeout are settings (`TRYON_DB_POOL`, `TRYON_DB_OVERFLOW`, `TRYON_THREADS`,
  `TRYON_DB_STATEMENT_TIMEOUT_MS`). No request holds a connection while waiting for MediaPipe, an AI provider or a website.
* Migration **0004**, additive only (3.0.3 runs on it unchanged, tested); its indexes are built `CONCURRENTLY`.

### Fixes
* AI recommendations answered 500 with SQLAlchemy 2.1 (the "also tried" query had no explicit join start). It is now also
  bounded (newest 2,000 sessions of the product, indexed) and cached: ~0.9 s -> 20 ms at 10 million events.
* AI recommendations no longer hold a database connection while the AI provider writes the reasons.
* Overview and admin session counts no longer scan every raw event.
* A dashboard that builds missing daily rollups on the fly no longer fails if that build is slow or blocked; it is
  logged and `tryon maintenance` builds the days.

### Admin and operations
* `GET /api/v1/admin/system` (the console's System page): live cameras per store and waiting shoppers (both
  processes), models, database size and pool, API p50/p95/p99 and 5xx for the last hour, CPU, memory, storage, event
  queue, caches. `tryon doctor` checks migration 0004, the browser-tracking files and the tracking process.
* Load-test tools: `tools/loadtest/` (seed stores, simulated shoppers with live cameras, 10-million-event generator, query
  timings with EXPLAIN).

### Upgrade
See `docs/DEPLOYMENT.md`, section 9 (backup, `git pull`, `pip install -e .`, `alembic upgrade head`, `tryon rollups`, new
settings, the tracking service and nginx files, restart, `tryon doctor`). New dependency: `tzdata`, on Windows only.

## 3.0.3

* Widget: the photo and the live camera picture always fit the window. On short windows (a laptop at 125–150 % zoom)
  the picture was cut off and the buttons were pushed out of view. Only `src/tryon/web/static/widget/widget.css` changed.

## 3.0.2

* **3D models from the product feed**: a feed product may carry `model_url` (a `.glb` on the store's own website). On
  *Synchronise*, TryOn downloads and attaches it to products without a model, exactly as an upload would (checked,
  normalised, placed). Other hosts are refused; dashboard uploads are never overwritten. The sync message lists any problems.

## 3.0.1

* AI recommendations recognise more frame styles: "hex" and "angular" frames count as geometric, and the store's own
  category text (for example WearGlasses' "Geometric") is used along with the product name and description.

## 3.0.0 — production release

### Removed
* The 24 bundled sunglasses frames, their 2D catalogue, the `/studio` site and its unauthenticated APIs (`/api/meta`,
  `/api/catalog`, `/api/recommend`, `/api/analyze`, the `/api/track` WebSocket), and the `tryon build` / `models3d generate` /
  `models3d add` commands. `/studio` now redirects home. Two of the frames remain as the demo sunglasses
  `SUN-DEMO-01` (gold aviator) and `SUN-DEMO-02` (round tortoise) in `data/demo_models/`, next to the other categories' demos.

### Four categories everywhere
* Sign-in and sign-up pages rebuilt: neutral TryOn mark (also the favicon), a 3D showcase that turns through sunglasses,
  a cap, earrings and a dress, and "What do you sell?" at sign-up.
* Landing page: no more "24 frames"; the live demo uses the demo sunglasses; FAQ on AI recommendations.
* Widget: category-neutral intake icon and texts, correct list titles for every category.

### AI recommendations (optional, billed)
* Multi-category ranking for this merchant's products: face shape for sunglasses, hats and earrings; body proportions for
  clothing; "also tried" and popularity. Optional one-sentence reasons written by Claude, OpenAI or Gemini.
* Off by default; the owner switches it on after accepting the price, can set a monthly cap and switch it off.
* Metering per month (`ai_usage`), invoices (`tryon invoices`), payment by bKash, SSLCommerz or Stripe (each off until its
  keys are set) or by transfer marked paid by an admin. Dashboard page **AI & billing**; admin billing view.

### Security and production hardening
* `TRYON_ENV=production` refuses unsafe settings; API docs hidden in production.
* Passwords: 10+ characters, common ones refused; lock-out after 5 wrong attempts; per-email and per-IP limits.
* Password change, password reset by email (or admin-made link), email confirmation, sign out everywhere (token versions).
* Security log (`audit_log`) and an admin view of it. Secret-key rotation is owner-only and logged.
* CSP and security headers on every page, HSTS on https, request IDs, consistent error bodies, JSON logs, body-size limits,
  `/healthz` and `/readyz`, explicit database pool settings, stricter WebSocket frame size.
* Privacy policy and terms written and filled from settings; analytics retention (`tryon maintenance`).

### Analytics
* SDK 2.1 `TryOn.track("add_to_cart" | "purchase")` with try-on attribution; the funnel try-on → cart → order and revenue
  after a try-on; recommendations shown / clicked.

### Dashboard
* New pages: **3D creator** (under construction), **AI & billing**. Settings: what you sell, password, sign out
  everywhere, email confirmation. Admin: AI usage, invoices, gateways, AI provider test, reset links, security log.
* `dashboard.py` (39 KB) split into `saas/api/dashboard/` by area.

### Upgrade
1. Back up the database and `storage/`.
2. Install, then `alembic upgrade head` (adds migration **0003**). Existing users are marked as email-confirmed.
3. Add the new settings to `.env` (see `.env.example`), set `TRYON_ENV=production`, run `python -m tryon doctor`.
4. Products that used the removed frames' SKUs (`TO-…`) keep their copied 3D files; nothing else is needed.
