-- TryOn database, revision 0004 (TryOn 3.1): scale and the two dashboards.
-- Applied by Alembic (migrations/versions/0004_scale.py). Statements are separated by a line containing only ';;'.
-- ADDITIVE ONLY: new tables, new columns with defaults, new indexes. TryOn 3.0.x keeps running on a database migrated to 0004.
-- The big indexes on events / tryon_sessions are NOT here: the migration builds them with CREATE INDEX CONCURRENTLY
-- (outside a transaction) so that shoppers' events keep being written while they are built.

-- ── tenants: why a store is suspended (shown to platform admins) ────────────
ALTER TABLE tenants
    ADD COLUMN IF NOT EXISTS status_reason VARCHAR(255) NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS status_changed_at TIMESTAMPTZ
;;
-- ── try-on sessions: outcome flags for the Shoppers list and how the live camera was tracked ──
ALTER TABLE tryon_sessions
    ADD COLUMN IF NOT EXISTS added_to_cart BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS purchased     BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS live_tracking VARCHAR(10) NOT NULL DEFAULT ''          -- '' | server | browser
;;
-- ── per-store plan limits and switches (one row per store; no row = platform defaults) ──
CREATE TABLE IF NOT EXISTS store_limits (
    tenant_id              INTEGER PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
    plan_name              VARCHAR(40)  NOT NULL DEFAULT '',
    monthly_sessions       INTEGER CHECK (monthly_sessions IS NULL OR monthly_sessions >= 0),        -- NULL = unlimited
    monthly_live_minutes   INTEGER CHECK (monthly_live_minutes IS NULL OR monthly_live_minutes >= 0),
    live_share_pct         SMALLINT CHECK (live_share_pct IS NULL OR live_share_pct BETWEEN 1 AND 100),  -- NULL = platform default
    requests_per_second    INTEGER CHECK (requests_per_second IS NULL OR requests_per_second > 0),   -- NULL = platform default
    browser_tracking       VARCHAR(10)  NOT NULL DEFAULT 'inherit' CHECK (browser_tracking IN ('inherit', 'on', 'off')),
    note                   VARCHAR(500) NOT NULL DEFAULT '',
    updated_at             TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_by             INTEGER REFERENCES users(id) ON DELETE SET NULL
)
;;
-- ── live-camera usage per store per day (seconds), for plans and the admin console ──
CREATE TABLE IF NOT EXISTS live_usage (
    tenant_id  INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    day        DATE NOT NULL,
    tracking   VARCHAR(10) NOT NULL,                       -- server | browser
    seconds    BIGINT  NOT NULL DEFAULT 0,
    sessions   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tenant_id, day, tracking)
)
;;
-- ── daily analytics rollups: one row per store, day, dimension and key ──────
-- dim: total | category | device | os | product | mode.  Dashboards read these instead of raw events.
CREATE TABLE IF NOT EXISTS daily_rollups (
    tenant_id          INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    day                DATE NOT NULL,
    dim                VARCHAR(12) NOT NULL,
    key                VARCHAR(80) NOT NULL DEFAULT '',
    sessions           INTEGER NOT NULL DEFAULT 0,
    live_sessions      INTEGER NOT NULL DEFAULT 0,
    photo_sessions     INTEGER NOT NULL DEFAULT 0,
    engaged_sessions   INTEGER NOT NULL DEFAULT 0,
    events_in_sessions BIGINT  NOT NULL DEFAULT 0,
    duration_seconds   DOUBLE PRECISION NOT NULL DEFAULT 0,
    duration_sessions  INTEGER NOT NULL DEFAULT 0,
    snapshots          INTEGER NOT NULL DEFAULT 0,
    product_switches   INTEGER NOT NULL DEFAULT 0,
    camera_errors      INTEGER NOT NULL DEFAULT 0,
    photos_analyzed    INTEGER NOT NULL DEFAULT 0,
    add_to_cart        INTEGER NOT NULL DEFAULT 0,
    purchases          INTEGER NOT NULL DEFAULT 0,
    add_to_cart_tried  INTEGER NOT NULL DEFAULT 0,
    purchases_tried    INTEGER NOT NULL DEFAULT 0,
    revenue_tried      NUMERIC(14, 2) NOT NULL DEFAULT 0,
    recs_shown         INTEGER NOT NULL DEFAULT 0,
    recs_clicked       INTEGER NOT NULL DEFAULT 0,
    built_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, day, dim, key)
)
;;
-- ── row-level security for the new tenant tables (same scheme as 0001-0003) ─
DO $rls$
DECLARE
    t text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tryon_tenant') THEN
        RAISE NOTICE 'Role tryon_tenant does not exist: row-level security stays off (application-level isolation still applies).';
        RETURN;
    END IF;
    FOREACH t IN ARRAY ARRAY['store_limits','live_usage','daily_rollups']
    LOOP
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO tryon_tenant', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON %I USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::int)$p$, t);
    END LOOP;
END
$rls$
