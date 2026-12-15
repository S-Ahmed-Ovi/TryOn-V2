# Local setup (Windows)

## Quickest: one click (3.2)

1. Install **Python 3.12** (tick *Add python.exe to PATH*) and **Docker Desktop**, and start Docker Desktop.
2. Double-click **`setup.bat`** in the TryOn folder. It installs everything, makes `.env`, starts a PostgreSQL container
   (`tryon-db`, port 5433), creates the tables and the first platform administrator. The sign-in details are in
   **`FIRST-LOGIN.txt`**.
3. Double-click **`start.bat`**. Admin console: http://localhost:8000/admin, merchant workspace: http://localhost:8000/app.

* An existing container: `setup.bat -Container protryon-db` (it reads that container's password itself).
* Your own PostgreSQL for Windows instead of Docker: put `TRYON_DATABASE_URL` in `.env`, then `setup.bat -NoDocker`.
* Forgot a password: `reset_password.bat` (lists the accounts) and `reset_password.bat EMAIL`. TryOn sends no email.
* One sign-in page for everyone (http://localhost:8000/app): the admin lands in the admin console, stores in their workspace.
* New stores that sign up wait for your approval: admin console -> Stores -> Waiting for approval.
* Running `setup.bat` again is safe: it only does what is missing.

## By hand (no Docker)

Tested layout for an HP ZBook-class laptop: Windows 10/11, Python 3.12, PostgreSQL 16, Node.js (optional), any recent
Chrome or Edge. Nothing needs a GPU.

## 1. Install the prerequisites (once)

1. **Python 3.12** from https://www.python.org/downloads/. Tick *Add python.exe to PATH*.
2. **PostgreSQL 14+** from https://www.postgresql.org/download/windows/ (default port 5432). Remember the password you
   set for the `postgres` user.
3. *(optional)* **Node.js 18+**: only for the JavaScript tests and the landing-page tools.

## 2. Install TryOn

In the project folder:

| Step | Double-click | Does |
|---|---|---|
| 1 | `install.bat` | creates `.venv`, installs the Python packages, downloads the body-tracking model (clothing), creates `.env` |
| 2 | edit `.env` | set `TRYON_DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/tryon_db` and a long random `TRYON_SECRET_KEY` |
| 3 | `setup_database.bat` | creates the `tryon_db` database if needed, applies every migration (0001 to 0005), runs `tryon doctor` |
| 4 | `run.bat` | starts TryOn on http://localhost:8000 |
| 5 *(optional)* | `seed_demo_merchants.bat` | creates two ordinary merchant accounts with placeholder products (WearCap on `localhost:5173`, WearDress on `localhost:5174`) and prints their keys |

If the body-model download failed (offline), run `fetch_models.bat` later. Until then, clothing products report
`tracker_unavailable`, and the other categories work.

## 3. Addresses

| Address | What |
|---|---|
| http://localhost:8000/app | Merchant dashboard (sign up / sign in) |
| http://localhost:8000/ | Landing page |
| http://localhost:8000/privacy, /terms | Legal pages (filled from `TRYON_OPERATOR_NAME`, `TRYON_CONTACT_*`) |
| http://localhost:8000/sdk/v2/tryon.js | SDK 2 (also `/widget.js`) |
| http://localhost:8000/docs/integration/README.md | Integration contract |
| http://localhost:8000/api/docs | Interactive API documentation |

## 4. First merchant in five minutes

1. Open `/app` → *Create account*.
2. *Website integration* → *Allowed domains* → add `localhost:5173` (your store's dev address).
3. *Products* → *New product*: ID `CAP-001`, category *Caps & hats* → *Create product*.
4. In *3D model*, open *Or use a demo model* → *Demo baseball cap*, or upload your `.glb`.
5. *Try-on configuration* shows it on the reference head. *Test in widget* opens the real widget.
6. Put the two lines from *Website integration → SDK 2* in your store page and open it on `http://localhost:5173`.

## 5. Two demo stores on one machine

WearCap and WearDress each run their own dev server (for example Vite on 5173 and 5174). Each uses its **own** public key
in its script tag, and each origin must be on its own merchant's allowed domains. Both talk to the same TryOn at
`http://localhost:8000`. TryOn treats them as two ordinary, isolated merchants.

## 6. Tests

`test.bat` runs the Python tests that need no database and the Node tests. Database and browser tests:

```bat
rem PostgreSQL integration tests (a separate, migrated database)
psql -U postgres -c "CREATE DATABASE tryon_test"
set TRYON_TEST_DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/tryon_test
set TRYON_DATABASE_URL=%TRYON_TEST_DATABASE_URL% && .venv\Scripts\python -m alembic upgrade head
.venv\Scripts\python -m pytest tests\test_saas_integration.py tests\test_multicategory_integration.py -v

rem Real-browser SDK/widget tests (Chrome or Edge, ffmpeg on PATH, a front-facing portrait)
.venv\Scripts\python -m pip install pytest playwright pillow
set TRYON_CHROME=C:\Program Files\Google\Chrome\Application\chrome.exe
set TRYON_E2E_PHOTO=C:\path\to\portrait.jpg
.venv\Scripts\python -m pytest tests\e2e\test_sdk_browser.py -v
```

## 7. Troubleshooting

| Symptom | Fix |
|---|---|
| `run.bat` says the database is not migrated | run `setup_database.bat` (or `migrate.bat`) |
| Store page: buttons show `error`, console says `origin_not_allowed` | add the page's exact `host:port` to *Allowed domains* (`localhost` and `127.0.0.1` are different) |
| Clothing shows *Tracker not installed* | `fetch_models.bat`, then restart `run.bat` |
| Live camera not offered on a phone | the page must be HTTPS (or localhost); use a tunnel with HTTPS for phone tests |
| An uploaded model is huge, tiny or sideways | *Try-on configuration*: change *Model units*, then *Rotate*. See `docs/integration/TRACKING_CONFIG_SPEC.md` § 2 |
| Upload refused with "Draco" / "meshopt" | export the model without compression |
