-- Prompt 06: The Co-worker Computer (PostgreSQL 16 with ENABLE + FORCE RLS)
-- Additive migration 0049 using current_setting('zonata.tenant_id', true).

CREATE TABLE IF NOT EXISTS coworker_nodes (
    node_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL DEFAULT 'linux',
    node_version TEXT NOT NULL DEFAULT '0.1.0',
    workspace_path TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ONLINE',
    key_hash TEXT NOT NULL,
    public_key TEXT NOT NULL DEFAULT '',
    signing_secret_ref TEXT NOT NULL DEFAULT '',
    free_disk_mb INTEGER,
    current_task TEXT NOT NULL DEFAULT '',
    last_seen_at DOUBLE PRECISION,
    revoked_at DOUBLE PRECISION,
    revoked_reason TEXT NOT NULL DEFAULT '',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cw_nodes_tenant_company ON coworker_nodes(tenant_id, company_id, status);
ALTER TABLE coworker_nodes ENABLE ROW LEVEL SECURITY;
ALTER TABLE coworker_nodes FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'coworker_nodes' AND policyname = 'tenant_isolation_coworker_nodes') THEN
        CREATE POLICY tenant_isolation_coworker_nodes ON coworker_nodes
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS coworker_pairing_codes (
    code_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    code_hash TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL DEFAULT '',
    expires_at DOUBLE PRECISION NOT NULL,
    used_at DOUBLE PRECISION,
    used_by_node_id TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cw_pair_tenant_company ON coworker_pairing_codes(tenant_id, company_id);
ALTER TABLE coworker_pairing_codes ENABLE ROW LEVEL SECURITY;
ALTER TABLE coworker_pairing_codes FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'coworker_pairing_codes' AND policyname = 'tenant_isolation_coworker_pairing_codes') THEN
        CREATE POLICY tenant_isolation_coworker_pairing_codes ON coworker_pairing_codes
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS coworker_pairing_lockouts (
    client_key TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT '__pairing__',
    attempts INTEGER NOT NULL DEFAULT 0,
    window_started_at DOUBLE PRECISION NOT NULL,
    locked_until DOUBLE PRECISION
);
ALTER TABLE coworker_pairing_lockouts ENABLE ROW LEVEL SECURITY;
ALTER TABLE coworker_pairing_lockouts FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'coworker_pairing_lockouts' AND policyname = 'tenant_isolation_coworker_pairing_lockouts') THEN
        CREATE POLICY tenant_isolation_coworker_pairing_lockouts ON coworker_pairing_lockouts
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS coworker_node_nonces (
    node_id TEXT NOT NULL,
    nonce TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    seen_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (node_id, nonce)
);
CREATE INDEX IF NOT EXISTS idx_cw_nonces_seen ON coworker_node_nonces(seen_at);
ALTER TABLE coworker_node_nonces ENABLE ROW LEVEL SECURITY;
ALTER TABLE coworker_node_nonces FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'coworker_node_nonces' AND policyname = 'tenant_isolation_coworker_node_nonces') THEN
        CREATE POLICY tenant_isolation_coworker_node_nonces ON coworker_node_nonces
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS coworker_node_tasks (
    task_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    node_id TEXT NOT NULL DEFAULT '',
    capability TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'COMPANY',
    action_type TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'QUEUED',
    autonomy_tier TEXT NOT NULL DEFAULT 'ACT_WITH_APPROVAL',
    approval_id TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL DEFAULT '{}',
    error_code TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    evidence_sha256 TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cw_tasks_tenant_status ON coworker_node_tasks(tenant_id, company_id, status, created_at);
CREATE INDEX IF NOT EXISTS idx_cw_tasks_node_status ON coworker_node_tasks(node_id, status);
ALTER TABLE coworker_node_tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE coworker_node_tasks FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'coworker_node_tasks' AND policyname = 'tenant_isolation_coworker_node_tasks') THEN
        CREATE POLICY tenant_isolation_coworker_node_tasks ON coworker_node_tasks
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS coworker_node_screenshots (
    screenshot_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    task_id TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    record_doc_id TEXT NOT NULL DEFAULT '',
    content_sha256 TEXT NOT NULL DEFAULT '',
    expires_at DOUBLE PRECISION NOT NULL,
    created_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cw_shots_tenant_exp ON coworker_node_screenshots(tenant_id, company_id, expires_at);
ALTER TABLE coworker_node_screenshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE coworker_node_screenshots FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'coworker_node_screenshots' AND policyname = 'tenant_isolation_coworker_node_screenshots') THEN
        CREATE POLICY tenant_isolation_coworker_node_screenshots ON coworker_node_screenshots
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS self_improvement_proposals (
    proposal_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    run_day TEXT NOT NULL,
    repo TEXT NOT NULL DEFAULT '',
    branch_name TEXT NOT NULL DEFAULT '',
    pr_url TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    evidence_sha256 TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'PROPOSED',
    requires_fix_lane INTEGER NOT NULL DEFAULT 0,
    record_doc_id TEXT NOT NULL DEFAULT '',
    created_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_si_prop_tenant_day ON self_improvement_proposals(tenant_id, company_id, run_day);
ALTER TABLE self_improvement_proposals ENABLE ROW LEVEL SECURITY;
ALTER TABLE self_improvement_proposals FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'self_improvement_proposals' AND policyname = 'tenant_isolation_self_improvement_proposals') THEN
        CREATE POLICY tenant_isolation_self_improvement_proposals ON self_improvement_proposals
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;
