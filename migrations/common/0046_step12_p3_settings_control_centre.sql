-- Prompt 03: Settings Control Centre — LLM usage ledger & UI migration state (SQLite / PostgreSQL portable)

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
    cost_usd REAL NOT NULL DEFAULT 0.0,
    downgraded INTEGER NOT NULL DEFAULT 0,
    downgrade_reason TEXT DEFAULT '',
    alert_level_pct INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_llm_usage_ledger_tenant_time
    ON llm_usage_ledger(tenant_id, company_id, created_at);

CREATE INDEX IF NOT EXISTS idx_llm_usage_ledger_dept_time
    ON llm_usage_ledger(tenant_id, company_id, department_id, created_at);

CREATE INDEX IF NOT EXISTS idx_llm_usage_ledger_agent_time
    ON llm_usage_ledger(tenant_id, company_id, agent_id, created_at);

CREATE TABLE IF NOT EXISTS settings_user_migration_state (
    tenant_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    migrated_at REAL NOT NULL,
    migrated_keys_json TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'ura.ui.settings.v1',
    PRIMARY KEY (tenant_id, user_id)
);
