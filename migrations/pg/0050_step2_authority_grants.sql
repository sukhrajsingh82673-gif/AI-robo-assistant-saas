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
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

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
