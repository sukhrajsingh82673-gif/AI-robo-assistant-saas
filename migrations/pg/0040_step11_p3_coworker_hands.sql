-- Step 11 Phase 3: Additive Migration for Host Replay Nonces & Assistant Undo/Memory Sources (PostgreSQL 16)

CREATE TABLE IF NOT EXISTS host_seen_nonces (
    nonce TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'tnt_primary',
    session_id TEXT NOT NULL,
    seen_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE host_seen_nonces ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'tnt_primary';

CREATE TABLE IF NOT EXISTS assistant_memory (
    memory_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT,
    user_id TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'PERSONAL',
    content TEXT NOT NULL,
    source_session_id TEXT,
    source_ref TEXT,
    source_url TEXT,
    confidence DOUBLE PRECISION DEFAULT 1.0,
    created_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE assistant_memory ADD COLUMN IF NOT EXISTS source_ref TEXT;
ALTER TABLE assistant_memory ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE assistant_memory ADD COLUMN IF NOT EXISTS confidence DOUBLE PRECISION DEFAULT 1.0;

CREATE INDEX IF NOT EXISTS idx_assistant_memory_user ON assistant_memory(tenant_id, user_id, created_at);

CREATE TABLE IF NOT EXISTS assistant_undo_snapshots (
    undo_token TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT,
    user_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    previous_state_json TEXT NOT NULL DEFAULT '{}',
    created_at DOUBLE PRECISION NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL,
    undone_at DOUBLE PRECISION
);

CREATE INDEX IF NOT EXISTS idx_assistant_undo_user ON assistant_undo_snapshots(tenant_id, user_id, created_at);

ALTER TABLE host_seen_nonces ENABLE ROW LEVEL SECURITY;
ALTER TABLE host_seen_nonces FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS host_seen_nonces_tenant_isolation ON host_seen_nonces;
CREATE POLICY host_seen_nonces_tenant_isolation ON host_seen_nonces
    USING (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''))
    WITH CHECK (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''));

ALTER TABLE assistant_memory ENABLE ROW LEVEL SECURITY;
ALTER TABLE assistant_memory FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS assistant_memory_tenant_isolation ON assistant_memory;
CREATE POLICY assistant_memory_tenant_isolation ON assistant_memory
    USING (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''))
    WITH CHECK (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''));

ALTER TABLE assistant_undo_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE assistant_undo_snapshots FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS assistant_undo_snapshots_tenant_isolation ON assistant_undo_snapshots;
CREATE POLICY assistant_undo_snapshots_tenant_isolation ON assistant_undo_snapshots
    USING (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''))
    WITH CHECK (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''));
