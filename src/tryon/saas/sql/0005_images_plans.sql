-- TryOn database, revision 0005 (TryOn 3.2): image try-on, editable plans, announcements and contact requests.
-- Applied by Alembic (migrations/versions/0005_images_plans.py). Statements are separated by a line containing only ';;'.
-- ADDITIVE ONLY: one new column with a default and new tables. TryOn 3.1.x keeps running on a database migrated to 0005.
-- Image try-on needs no new table: a product's try-on image is an `assets` row with asset_type = 'image' (already allowed).

-- ── products: which try-on to use when a product has both a 3D model and an image ──
ALTER TABLE products
    ADD COLUMN IF NOT EXISTS tryon_mode VARCHAR(10) NOT NULL DEFAULT 'auto'      -- auto (3D first) | model | image
;;
-- ── plans the platform admin edits in the console; applied to a store by copying the limits to store_limits ──
-- Platform data (no tenant_id): only the platform's own connection reads it; the tenant role has no access.
CREATE TABLE IF NOT EXISTS plans (
    id                    SERIAL PRIMARY KEY,
    key                   VARCHAR(40)  NOT NULL UNIQUE,
    name                  VARCHAR(80)  NOT NULL,
    tagline               VARCHAR(200) NOT NULL DEFAULT '',
    features              JSONB        NOT NULL DEFAULT '[]'::jsonb,           -- list of short lines shown on the landing page
    price_label           VARCHAR(80)  NOT NULL DEFAULT 'Contact us',
    monthly_sessions      INTEGER CHECK (monthly_sessions IS NULL OR monthly_sessions >= 0),        -- NULL = unlimited
    monthly_live_minutes  INTEGER CHECK (monthly_live_minutes IS NULL OR monthly_live_minutes >= 0),
    requests_per_second   INTEGER CHECK (requests_per_second IS NULL OR requests_per_second > 0),
    browser_tracking      VARCHAR(10)  NOT NULL DEFAULT 'inherit' CHECK (browser_tracking IN ('inherit', 'on', 'off')),
    public                BOOLEAN      NOT NULL DEFAULT TRUE,                  -- shown on the landing page
    highlighted           BOOLEAN      NOT NULL DEFAULT FALSE,
    sort                  INTEGER      NOT NULL DEFAULT 0,
    active                BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at            TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at            TIMESTAMPTZ  NOT NULL DEFAULT now()
)
;;
INSERT INTO plans (key, name, tagline, features, monthly_sessions, monthly_live_minutes, sort, highlighted) VALUES
    ('starter', 'Starter', 'For a first store trying virtual try-on.',
     '["Up to 2,000 try-on sessions a month", "3D and image try-on", "Photo try-on", "Email support"]'::jsonb, 2000, 300, 10, FALSE),
    ('growth', 'Growth', 'For stores with steady traffic.',
     '["Up to 15,000 try-on sessions a month", "3D and image try-on", "Live camera try-on", "Shopper insights"]'::jsonb, 15000, 3000, 20, TRUE),
    ('business', 'Business', 'For large catalogues and campaigns.',
     '["Custom session volume", "Everything in Growth", "AI recommendations", "Priority support"]'::jsonb, NULL, NULL, 30, FALSE)
ON CONFLICT (key) DO NOTHING
;;
-- ── one message for every merchant (maintenance, news) ──
CREATE TABLE IF NOT EXISTS announcements (
    id          SERIAL PRIMARY KEY,
    message     VARCHAR(500) NOT NULL,
    level       VARCHAR(10)  NOT NULL DEFAULT 'info' CHECK (level IN ('info', 'warning')),
    active      BOOLEAN      NOT NULL DEFAULT TRUE,
    ends_at     TIMESTAMPTZ,
    created_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
)
;;
-- ── "Contact us" requests from the landing page (what the visitor typed; nothing else is recorded) ──
CREATE TABLE IF NOT EXISTS contact_requests (
    id          SERIAL PRIMARY KEY,
    name        VARCHAR(120) NOT NULL,
    email       VARCHAR(255) NOT NULL,
    company     VARCHAR(160) NOT NULL DEFAULT '',
    phone       VARCHAR(40)  NOT NULL DEFAULT '',
    website     VARCHAR(255) NOT NULL DEFAULT '',
    plan_key    VARCHAR(40)  NOT NULL DEFAULT '',
    message     VARCHAR(2000) NOT NULL DEFAULT '',
    status      VARCHAR(10)  NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'contacted', 'closed')),
    note        VARCHAR(500) NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
)
;;
CREATE INDEX IF NOT EXISTS ix_contact_requests_time ON contact_requests (created_at DESC)
