# Changelog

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
