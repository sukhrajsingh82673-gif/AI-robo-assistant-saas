-- Step 11 Phase 2: Additive Migration for Dynamic Model Registry & Encrypted ADK Sessions (SQLite / Common)

CREATE TABLE IF NOT EXISTS llm_model_registry (
    registry_key TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    context_window INTEGER NOT NULL DEFAULT 128000,
    input_micro_per_1k INTEGER NOT NULL DEFAULT 500,
    output_micro_per_1k INTEGER NOT NULL DEFAULT 1500,
    data_policy TEXT NOT NULL DEFAULT 'STANDARD',
    eval_score REAL NOT NULL DEFAULT 0.0,
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    discovered_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS adk_sessions (
    session_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    ciphertext_b64 TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_adk_sessions_tenant ON adk_sessions(tenant_id, company_id);
