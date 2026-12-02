-- Step 11 Phase 4: Additive Migration for Open Agent Skills, Connector Handoff & MCP Events Webhooks (SQLite / Common)

CREATE TABLE IF NOT EXISTS agent_skills (
    skill_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '1.0.0',
    source TEXT NOT NULL DEFAULT 'local',
    commit_sha TEXT,
    license TEXT NOT NULL,
    scripts_json TEXT NOT NULL DEFAULT '[]',
    permissions_json TEXT NOT NULL DEFAULT '{}',
    evaluation_score REAL NOT NULL DEFAULT 0.0,
    content_sha256 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    skill_path TEXT,
    body_markdown TEXT NOT NULL DEFAULT '',
    sop_category TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE (tenant_id, company_id, name)
);

CREATE INDEX IF NOT EXISTS idx_agent_skills_scope ON agent_skills(tenant_id, company_id, status);

CREATE TABLE IF NOT EXISTS connector_handoff_sessions (
    handoff_token TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'default',
    connector_id TEXT NOT NULL,
    owner_user_id TEXT NOT NULL,
    provider_name TEXT NOT NULL,
    openapi_url TEXT,
    scopes_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'AWAITING_OWNER_CREDENTIALS',
    expires_at REAL NOT NULL,
    completed_at REAL,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_connector_handoff_scope ON connector_handoff_sessions(tenant_id, company_id, status);

CREATE TABLE IF NOT EXISTS webhook_subscriptions (
    webhook_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'default',
    target_url TEXT NOT NULL,
    events_json TEXT NOT NULL DEFAULT '["*"]',
    secret_ciphertext TEXT NOT NULL,
    previous_secret_ciphertext TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_by TEXT NOT NULL,
    expires_at REAL,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_webhook_subs_scope ON webhook_subscriptions(tenant_id, company_id, status);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    delivery_id TEXT PRIMARY KEY,
    webhook_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'default',
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    attempts INTEGER NOT NULL DEFAULT 0,
    http_status INTEGER,
    last_error TEXT,
    created_at REAL NOT NULL,
    delivered_at REAL
);

CREATE INDEX IF NOT EXISTS idx_webhook_deliv_scope ON webhook_deliveries(tenant_id, webhook_id, status);
