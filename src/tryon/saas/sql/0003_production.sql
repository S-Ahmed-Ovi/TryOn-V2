-- TryOn database, revision 0003: production hardening, AI recommendations and billing.
-- Applied by Alembic (migrations/versions/0003_production.py). Statements are separated by a line containing only ';;'.

-- ── accounts: session revocation, lock-out, email verification ─────────────
ALTER TABLE users
    ADD COLUMN token_version       INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN email_verified_at   TIMESTAMPTZ,
    ADD COLUMN failed_logins       INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN locked_until        TIMESTAMPTZ,
    ADD COLUMN last_login_at       TIMESTAMPTZ,
    ADD COLUMN password_changed_at TIMESTAMPTZ
;;
-- accounts that existed before email verification count as verified
UPDATE users SET email_verified_at = created_at WHERE email_verified_at IS NULL
;;
-- ── tenants: what they sell, AI recommendations (opt-in, billed), billing contact ──
ALTER TABLE tenants
    ADD COLUMN sells            VARCHAR(80) NOT NULL DEFAULT '',
    ADD COLUMN ai_enabled       BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN ai_explanations  BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN ai_monthly_cap   INTEGER CHECK (ai_monthly_cap IS NULL OR ai_monthly_cap >= 0),
    ADD COLUMN ai_enabled_at    TIMESTAMPTZ,
    ADD COLUMN ai_enabled_by    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    ADD COLUMN billing_email    VARCHAR(255) NOT NULL DEFAULT ''
;;
-- ── AI usage per tenant per month ───────────────────────────────────────────
CREATE TABLE ai_usage (
    id          SERIAL PRIMARY KEY,
    tenant_id   INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    period      CHAR(7) NOT NULL,
    requests    INTEGER NOT NULL DEFAULT 0,
    ai_calls    INTEGER NOT NULL DEFAULT 0,
    tokens_in   BIGINT NOT NULL DEFAULT 0,
    tokens_out  BIGINT NOT NULL DEFAULT 0,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, period)
)
;;
-- ── invoices and payments ───────────────────────────────────────────────────
CREATE TABLE invoices (
    id            SERIAL PRIMARY KEY,
    tenant_id     INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    number        VARCHAR(40) NOT NULL UNIQUE,
    period        CHAR(7) NOT NULL,
    currency      VARCHAR(8) NOT NULL DEFAULT 'BDT',
    lines         JSONB NOT NULL DEFAULT '[]'::jsonb,
    amount        NUMERIC(12, 2) NOT NULL DEFAULT 0,
    status        VARCHAR(20) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'paid', 'void')),
    provider      VARCHAR(20) NOT NULL DEFAULT '',
    provider_ref  VARCHAR(160) NOT NULL DEFAULT '',
    note          TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    due_at        TIMESTAMPTZ,
    paid_at       TIMESTAMPTZ,
    UNIQUE (tenant_id, period)
)
;;
CREATE TABLE payments (
    id            SERIAL PRIMARY KEY,
    tenant_id     INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    invoice_id    INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    provider      VARCHAR(20) NOT NULL,
    provider_ref  VARCHAR(160) NOT NULL DEFAULT '',
    amount        NUMERIC(12, 2) NOT NULL DEFAULT 0,
    currency      VARCHAR(8) NOT NULL DEFAULT 'BDT',
    status        VARCHAR(20) NOT NULL DEFAULT 'started' CHECK (status IN ('started', 'paid', 'failed')),
    raw           JSONB,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
)
;;
CREATE INDEX ix_payments_ref ON payments (provider, provider_ref)
;;
-- ── audit log (sensitive account and billing actions) ───────────────────────
CREATE TABLE audit_log (
    id          BIGSERIAL PRIMARY KEY,
    tenant_id   INTEGER REFERENCES tenants(id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action      VARCHAR(60) NOT NULL,
    ip          VARCHAR(64) NOT NULL DEFAULT '',
    detail      JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
)
;;
CREATE INDEX ix_audit_tenant_time ON audit_log (tenant_id, created_at DESC)
;;
-- analytics: the conversion funnel reads events by type and time
CREATE INDEX IF NOT EXISTS ix_events_tenant_type_time ON events (tenant_id, event_type, created_at)
;;
-- ── row-level security for the new tenant tables (same scheme as 0001/0002) ─
DO $rls$
DECLARE
    t text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tryon_tenant') THEN
        RAISE NOTICE 'Role tryon_tenant does not exist: row-level security stays off (application-level isolation still applies).';
        RETURN;
    END IF;
    FOREACH t IN ARRAY ARRAY['ai_usage','invoices','payments']
    LOOP
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO tryon_tenant', t);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON %I USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::int)$p$, t);
    END LOOP;
    EXECUTE 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO tryon_tenant';
END
$rls$
