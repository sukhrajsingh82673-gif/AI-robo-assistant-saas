-- Step 11 Phase 2: Additive Migration for Dynamic Model Registry & Encrypted ADK Sessions (PostgreSQL 16)

CREATE TABLE IF NOT EXISTS llm_model_registry (
    registry_key TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    context_window INTEGER NOT NULL DEFAULT 128000,
    input_micro_per_1k BIGINT NOT NULL DEFAULT 500,
    output_micro_per_1k BIGINT NOT NULL DEFAULT 1500,
    data_policy TEXT NOT NULL DEFAULT 'STANDARD',
    eval_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    discovered_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS adk_sessions (
    session_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    ciphertext_b64 TEXT NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_adk_sessions_tenant ON adk_sessions(tenant_id, company_id);

ALTER TABLE adk_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE adk_sessions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS adk_sessions_tenant_isolation ON adk_sessions;
CREATE POLICY adk_sessions_tenant_isolation ON adk_sessions
    USING (
        tenant_id = NULLIF(current_setting('zonata.tenant_id', true), '')
        AND company_id = NULLIF(current_setting('zonata.company_id', true), '')
    )
    WITH CHECK (
        tenant_id = NULLIF(current_setting('zonata.tenant_id', true), '')
        AND company_id = NULLIF(current_setting('zonata.company_id', true), '')
    );
