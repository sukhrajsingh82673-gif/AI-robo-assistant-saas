-- Step 2 Part B PR 1: Persistent, tenant-scoped AuthorityGateway grants (common / SQLite)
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

CREATE INDEX IF NOT EXISTS idx_authority_grants_tenant_identity
    ON authority_grants(tenant_id, identity_id, operation, resource, revoked);
