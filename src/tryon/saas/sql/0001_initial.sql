-- TryOn database, revision 0001. Applied by Alembic (migrations/versions/0001_initial.py).
-- Statements are separated by a line containing only ';;' so they can be run one by one.

CREATE TABLE users (
    id                SERIAL PRIMARY KEY,
    email             VARCHAR(255) NOT NULL UNIQUE,
    name              VARCHAR(160) NOT NULL DEFAULT '',
    password_hash     VARCHAR(255) NOT NULL,
    is_platform_admin BOOLEAN NOT NULL DEFAULT FALSE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
)
;;
CREATE TABLE tenants (
    id         SERIAL PRIMARY KEY,
    public_id  VARCHAR(32) NOT NULL UNIQUE,
    name       VARCHAR(160) NOT NULL,
    slug       VARCHAR(80) NOT NULL UNIQUE,
    status     VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
;;
CREATE TABLE tenant_members (
    id        SERIAL PRIMARY KEY,
    tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role      VARCHAR(20) NOT NULL DEFAULT 'owner',
    UNIQUE (tenant_id, user_id)
)
;;
CREATE TABLE api_keys (
    id            SERIAL PRIMARY KEY,
    tenant_id     INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    label         VARCHAR(80) NOT NULL DEFAULT 'Default',
    public_key    VARCHAR(80) NOT NULL UNIQUE,
    secret_prefix VARCHAR(16) NOT NULL DEFAULT '',
    secret_hash   VARCHAR(128) NOT NULL,
    status        VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    rotated_at    TIMESTAMPTZ
)
;;
CREATE TABLE connected_stores (
    id                SERIAL PRIMARY KEY,
    tenant_id         INTEGER NOT NULL UNIQUE REFERENCES tenants(id) ON DELETE CASCADE,
    store_name        VARCHAR(160) NOT NULL,
    store_url         VARCHAR(500) NOT NULL,
    integration_type  VARCHAR(40) NOT NULL DEFAULT 'custom_api',
    catalog_path      VARCHAR(300) NOT NULL DEFAULT '/api/integration/products',
    sync_token        VARCHAR(255) NOT NULL DEFAULT '',
    status            VARCHAR(20) NOT NULL DEFAULT 'pending',
    last_error        TEXT,
    last_synced_at    TIMESTAMPTZ,
    last_sync_summary JSONB,
    sdk_last_seen_at  TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
)
;;
CREATE TABLE allowed_domains (
    id         SERIAL PRIMARY KEY,
    tenant_id  INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    domain     VARCHAR(255) NOT NULL,
    status     VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, domain)
)
;;
CREATE TABLE products (
    id                  SERIAL PRIMARY KEY,
    tenant_id           INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    external_product_id VARCHAR(120) NOT NULL,
    sku                 VARCHAR(80) NOT NULL,
    name                VARCHAR(255) NOT NULL,
    description         TEXT NOT NULL DEFAULT '',
    price               NUMERIC(10, 2),
    currency            VARCHAR(8) NOT NULL DEFAULT 'USD',
    image_url           VARCHAR(1000) NOT NULL DEFAULT '',
    category            VARCHAR(80) NOT NULL DEFAULT '',
    frame_shape         VARCHAR(40) NOT NULL DEFAULT '',
    status              VARCHAR(20) NOT NULL DEFAULT 'active',
    published           BOOLEAN NOT NULL DEFAULT TRUE,
    last_synced_at      TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, external_product_id),
    UNIQUE (tenant_id, sku)
)
;;
CREATE TABLE product_variants (
    id                  SERIAL PRIMARY KEY,
    tenant_id           INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    product_id          INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    external_variant_id VARCHAR(120) NOT NULL,
    color               VARCHAR(80) NOT NULL DEFAULT '',
    sku                 VARCHAR(80) NOT NULL DEFAULT '',
    UNIQUE (tenant_id, product_id, external_variant_id)
)
;;
CREATE TABLE assets (
    id             SERIAL PRIMARY KEY,
    tenant_id      INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    product_id     INTEGER REFERENCES products(id) ON DELETE SET NULL,
    asset_type     VARCHAR(20) NOT NULL DEFAULT 'glb',
    name           VARCHAR(255) NOT NULL DEFAULT '',
    sku_hint       VARCHAR(80) NOT NULL DEFAULT '',
    source         VARCHAR(20) NOT NULL DEFAULT 'upload',
    storage_path   VARCHAR(500) NOT NULL,
    file_url       VARCHAR(500) NOT NULL DEFAULT '',
    size_bytes     INTEGER NOT NULL DEFAULT 0,
    status         VARCHAR(20) NOT NULL DEFAULT 'ready',
    status_message VARCHAR(500) NOT NULL DEFAULT '',
    meta           JSONB,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
)
;;
CREATE UNIQUE INDEX uq_assets_product ON assets (product_id) WHERE product_id IS NOT NULL
;;
CREATE TABLE widget_settings (
    id              SERIAL PRIMARY KEY,
    tenant_id       INTEGER NOT NULL UNIQUE REFERENCES tenants(id) ON DELETE CASCADE,
    primary_color   VARCHAR(9) NOT NULL DEFAULT '#111111',
    secondary_color VARCHAR(9) NOT NULL DEFAULT '#f4f1ec',
    logo_url        VARCHAR(1000) NOT NULL DEFAULT '',
    button_text     VARCHAR(60) NOT NULL DEFAULT 'Try on virtually',
    language        VARCHAR(10) NOT NULL DEFAULT 'en',
    settings_json   JSONB
)
;;
CREATE TABLE events (
    id         BIGSERIAL PRIMARY KEY,
    tenant_id  INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    session_id VARCHAR(64) NOT NULL DEFAULT '',
    product_id INTEGER REFERENCES products(id) ON DELETE SET NULL,
    sku        VARCHAR(80) NOT NULL DEFAULT '',
    event_type VARCHAR(40) NOT NULL,
    origin     VARCHAR(255) NOT NULL DEFAULT '',
    meta       JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
;;
CREATE INDEX ix_events_tenant_time ON events (tenant_id, created_at DESC)
;;
CREATE INDEX ix_products_tenant ON products (tenant_id)
;;
CREATE INDEX ix_assets_tenant ON assets (tenant_id)
;;
-- ── Row-level security ───────────────────────────────────────────────────────
-- The application connects as your normal database user (owner of the tables, so RLS does not apply to it) and, for
-- tenant requests, runs "SET LOCAL ROLE tryon_tenant" + set_config('app.tenant_id', ...). That role is NOT the owner, so
-- the policies below apply: it can only see and change rows whose tenant_id matches. If the role cannot be created
-- (limited database user) the block is skipped and TryOn falls back to application-level scoping, which is always on.
DO $rls$
DECLARE
    t text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tryon_tenant') THEN
        BEGIN
            CREATE ROLE tryon_tenant NOLOGIN;
        EXCEPTION WHEN insufficient_privilege THEN
            RAISE NOTICE 'Could not create role tryon_tenant: row-level security is not enabled (application-level isolation still applies).';
            RETURN;
        END;
    END IF;
    BEGIN
        EXECUTE format('GRANT %I TO %I', 'tryon_tenant', current_user);
    EXCEPTION WHEN OTHERS THEN
        NULL;   -- already a member (superuser / owner) or not allowed
    END;
    EXECUTE 'GRANT USAGE ON SCHEMA public TO tryon_tenant';
    EXECUTE 'GRANT SELECT ON tenants TO tryon_tenant';
    FOREACH t IN ARRAY ARRAY['api_keys','connected_stores','allowed_domains','products','product_variants','assets','widget_settings','events']
    LOOP
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO tryon_tenant', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON %I USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::int)$p$, t);
    END LOOP;
    EXECUTE 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO tryon_tenant';
END
$rls$
