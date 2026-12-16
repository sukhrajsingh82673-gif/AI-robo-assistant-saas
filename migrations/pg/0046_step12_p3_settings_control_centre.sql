-- Prompt 03 / 03b: Settings Control Centre Tables & Forced Tenant RLS (PostgreSQL 16)

CREATE TABLE IF NOT EXISTS llm_usage_ledger (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'comp_primary',
    department_id TEXT,
    agent_id TEXT,
    user_id TEXT,
    task_class TEXT NOT NULL DEFAULT 'chat',
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    requested_max_tokens INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    downgraded INTEGER NOT NULL DEFAULT 0,
    downgrade_reason TEXT DEFAULT '',
    alert_level_pct INTEGER NOT NULL DEFAULT 0,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_llm_usage_ledger_tenant_time
    ON llm_usage_ledger(tenant_id, company_id, created_at);

CREATE INDEX IF NOT EXISTS idx_llm_usage_ledger_dept_time
    ON llm_usage_ledger(tenant_id, company_id, department_id, created_at);

CREATE INDEX IF NOT EXISTS idx_llm_usage_ledger_agent_time
    ON llm_usage_ledger(tenant_id, company_id, agent_id, created_at);

ALTER TABLE llm_usage_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE llm_usage_ledger FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'llm_usage_ledger' AND policyname = 'tenant_isolation_llm_usage_ledger') THEN
        CREATE POLICY tenant_isolation_llm_usage_ledger ON llm_usage_ledger
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS settings_user_migration_state (
    tenant_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    migrated_at DOUBLE PRECISION NOT NULL,
    migrated_keys_json TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'ura.ui.settings.v1',
    PRIMARY KEY (tenant_id, user_id)
);

ALTER TABLE settings_user_migration_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_user_migration_state FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'settings_user_migration_state' AND policyname = 'tenant_isolation_settings_user_migration_state') THEN
        CREATE POLICY tenant_isolation_settings_user_migration_state ON settings_user_migration_state
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

-- Enforce tenant isolation RLS across all Settings V2 tenant_id-bearing tables.
ALTER TABLE settings_values ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_values FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'settings_values' AND policyname = 'tenant_isolation_settings_values') THEN
        CREATE POLICY tenant_isolation_settings_values ON settings_values
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

ALTER TABLE settings_audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_audit FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'settings_audit' AND policyname = 'tenant_isolation_settings_audit') THEN
        CREATE POLICY tenant_isolation_settings_audit ON settings_audit
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

ALTER TABLE secrets ENABLE ROW LEVEL SECURITY;
ALTER TABLE secrets FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'secrets' AND policyname = 'tenant_isolation_secrets') THEN
        CREATE POLICY tenant_isolation_secrets ON secrets
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

ALTER TABLE settings_presets ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_presets FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'settings_presets' AND policyname = 'tenant_isolation_settings_presets') THEN
        CREATE POLICY tenant_isolation_settings_presets ON settings_presets
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

ALTER TABLE user_company_roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_company_roles FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'user_company_roles' AND policyname = 'tenant_isolation_user_company_roles') THEN
        CREATE POLICY tenant_isolation_user_company_roles ON user_company_roles
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

ALTER TABLE settings_approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_approvals FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'settings_approvals' AND policyname = 'tenant_isolation_settings_approvals') THEN
        CREATE POLICY tenant_isolation_settings_approvals ON settings_approvals
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

ALTER TABLE settings_revision ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_revision FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'settings_revision' AND policyname = 'tenant_isolation_settings_revision') THEN
        CREATE POLICY tenant_isolation_settings_revision ON settings_revision
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;
