-- Step 2 Part B PR 1: Persistent, tenant-scoped AuthorityGateway grants (PostgreSQL 16 + forced RLS)
-- Additive migration 0050 using current_setting('zonata.tenant_id', true).

CREATE TABLE IF NOT EXISTS authority_grants (
    grant_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    identity_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    resource TEXT NOT NULL,
    granted_by TEXT NOT NULL,
    granted_by_type TEXT NOT NULL,
    issued_at DOUBLE PRECISION NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    revoked_reason TEXT NOT NULL DEFAULT '',
    revoked_by TEXT NOT NULL DEFAULT '',
    revoked_at DOUBLE PRECISION,
    used_at DOUBLE PRECISION,
    used_by_action_id TEXT NOT NULL DEFAULT '',
    single_use INTEGER NOT NULL DEFAULT 1,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

ALTER TABLE authority_grants ADD COLUMN IF NOT EXISTS used_at DOUBLE PRECISION;
ALTER TABLE authority_grants ADD COLUMN IF NOT EXISTS used_by_action_id TEXT NOT NULL DEFAULT '';
ALTER TABLE authority_grants ADD COLUMN IF NOT EXISTS single_use INTEGER NOT NULL DEFAULT 1;

CREATE INDEX IF NOT EXISTS idx_authority_grants_tenant_identity
    ON authority_grants(tenant_id, identity_id, operation, resource, revoked);

ALTER TABLE authority_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE authority_grants FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE tablename = 'authority_grants'
          AND policyname = 'tenant_isolation_authority_grants'
    ) THEN
        CREATE POLICY tenant_isolation_authority_grants ON authority_grants
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

-- Additive columns on action_approvals for atomic single-use consumption and resource binding
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'action_approvals'
    ) THEN
        ALTER TABLE action_approvals ADD COLUMN IF NOT EXISTS used_at DOUBLE PRECISION;
        ALTER TABLE action_approvals ADD COLUMN IF NOT EXISTS used_by_action_id TEXT;
        ALTER TABLE action_approvals ADD COLUMN IF NOT EXISTS resource TEXT;
        -- Upgrade 32-bit REAL epoch timestamps (which round to 128s buckets on PG16!)
        -- to lossless 64-bit DOUBLE PRECISION so approval expiry is exact.
        ALTER TABLE action_approvals ALTER COLUMN expires_at TYPE DOUBLE PRECISION;
        ALTER TABLE action_approvals ALTER COLUMN created_at TYPE DOUBLE PRECISION;
        ALTER TABLE action_approvals ALTER COLUMN decided_at TYPE DOUBLE PRECISION;
    END IF;
END $$;
