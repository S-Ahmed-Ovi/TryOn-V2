-- TryOn database, revision 0002: multi-category try-on. Applied by Alembic (migrations/versions/0002_multicategory.py).
-- Extends 0001 without replacing anything: existing products become 'sunglasses', existing assets the 'main' slot.
-- Statements are separated by a line containing only ';;'.

-- ── categories (platform-owned reference data; every tenant can read it) ──────
CREATE TABLE categories (
    key        VARCHAR(20) PRIMARY KEY,
    label      VARCHAR(80) NOT NULL,
    tracker    VARCHAR(10) NOT NULL CHECK (tracker IN ('face', 'pose')),
    adapter    VARCHAR(40) NOT NULL,
    quality    VARCHAR(20) NOT NULL DEFAULT 'tracked',
    sort       INTEGER NOT NULL DEFAULT 0,
    active     BOOLEAN NOT NULL DEFAULT TRUE
)
;;
INSERT INTO categories (key, label, tracker, adapter, quality, sort) VALUES
    ('sunglasses', 'Sunglasses & eyewear', 'face', 'sunglasses', 'tracked', 1),
    ('headwear', 'Caps & hats', 'face', 'headwear', 'tracked', 2),
    ('earrings', 'Earrings', 'face', 'earrings', 'estimated', 3),
    ('clothing', 'Dresses & clothing', 'pose', 'clothing', 'estimated', 4)
;;
-- ── products: category, origin of the record, extra attributes ──────────────
ALTER TABLE products
    ADD COLUMN category_key VARCHAR(20) NOT NULL DEFAULT 'sunglasses' REFERENCES categories(key),
    ADD COLUMN source       VARCHAR(20) NOT NULL DEFAULT 'sync' CHECK (source IN ('sync', 'manual', 'api')),
    ADD COLUMN product_url  VARCHAR(1000) NOT NULL DEFAULT '',
    ADD COLUMN attributes   JSONB
;;
CREATE INDEX ix_products_tenant_category ON products (tenant_id, category_key)
;;
-- ── product images (a gallery; products.image_url stays the main picture) ───
CREATE TABLE product_images (
    id         SERIAL PRIMARY KEY,
    tenant_id  INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    url        VARCHAR(1000) NOT NULL,
    alt        VARCHAR(255) NOT NULL DEFAULT '',
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
;;
CREATE INDEX ix_product_images_product ON product_images (tenant_id, product_id, position)
;;
-- ── 3D assets: category, slot (earrings may have left/right models), source format, validation report ──
ALTER TABLE assets
    ADD COLUMN category_key VARCHAR(20) REFERENCES categories(key),
    ADD COLUMN slot         VARCHAR(20) NOT NULL DEFAULT 'main',
    ADD COLUMN format       VARCHAR(10) NOT NULL DEFAULT 'glb',
    ADD COLUMN validation   JSONB
;;
UPDATE assets SET category_key = 'sunglasses' WHERE category_key IS NULL
;;
DROP INDEX IF EXISTS uq_assets_product
;;
CREATE UNIQUE INDEX uq_assets_product_slot ON assets (product_id, slot) WHERE product_id IS NOT NULL
;;
-- ── tracking configuration: how a product's model(s) sit on the tracked face / body (one per product) ──
CREATE TABLE tracking_configs (
    id           SERIAL PRIMARY KEY,
    tenant_id    INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    product_id   INTEGER NOT NULL UNIQUE REFERENCES products(id) ON DELETE CASCADE,
    category_key VARCHAR(20) NOT NULL REFERENCES categories(key),
    config       JSONB NOT NULL,
    version      INTEGER NOT NULL DEFAULT 1,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
)
;;
CREATE INDEX ix_tracking_configs_tenant ON tracking_configs (tenant_id)
;;
-- ── try-on sessions: one row per widget session (analytics: devices, categories, duration) ──
CREATE TABLE tryon_sessions (
    id            BIGSERIAL PRIMARY KEY,
    tenant_id     INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    session_id    VARCHAR(64) NOT NULL UNIQUE,
    product_id    INTEGER REFERENCES products(id) ON DELETE SET NULL,
    sku           VARCHAR(80) NOT NULL DEFAULT '',
    category_key  VARCHAR(20) NOT NULL DEFAULT '',
    origin        VARCHAR(255) NOT NULL DEFAULT '',
    device        VARCHAR(20) NOT NULL DEFAULT 'unknown',
    os            VARCHAR(40) NOT NULL DEFAULT '',
    browser       VARCHAR(40) NOT NULL DEFAULT '',
    sdk_version   VARCHAR(20) NOT NULL DEFAULT '',
    modes         VARCHAR(40) NOT NULL DEFAULT '',
    events_count  INTEGER NOT NULL DEFAULT 0,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_event_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
;;
CREATE INDEX ix_tryon_sessions_tenant_time ON tryon_sessions (tenant_id, started_at DESC)
;;
-- ── events: denormalised category and device for fast breakdowns ───────────
ALTER TABLE events
    ADD COLUMN category_key VARCHAR(20) NOT NULL DEFAULT '',
    ADD COLUMN device       VARCHAR(20) NOT NULL DEFAULT ''
;;
UPDATE events SET category_key = 'sunglasses' WHERE category_key = ''
;;
-- ── keys: when a key was last used (shown in the dashboard) ─────────────────
ALTER TABLE api_keys ADD COLUMN last_used_at TIMESTAMPTZ
;;
-- ── row-level security for the new tenant tables (same scheme as 0001) ─────
DO $rls$
DECLARE
    t text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tryon_tenant') THEN
        RAISE NOTICE 'Role tryon_tenant does not exist: row-level security stays off (application-level isolation still applies).';
        RETURN;
    END IF;
    EXECUTE 'GRANT SELECT ON categories TO tryon_tenant';
    FOREACH t IN ARRAY ARRAY['product_images','tracking_configs','tryon_sessions']
    LOOP
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO tryon_tenant', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON %I USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::int)$p$, t);
    END LOOP;
    EXECUTE 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO tryon_tenant';
END
$rls$
