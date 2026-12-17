-- Prompt 04: LLM Gateway live catalogue, per-key rate limits, deferred queue, eval scores & thinking ledger columns (PostgreSQL 16 + Forced RLS)

ALTER TABLE llm_usage_ledger ADD COLUMN IF NOT EXISTS thinking_tokens INTEGER NOT NULL DEFAULT 0;
ALTER TABLE llm_usage_ledger ADD COLUMN IF NOT EXISTS thinking_budget INTEGER NOT NULL DEFAULT 0;
ALTER TABLE llm_usage_ledger ADD COLUMN IF NOT EXISTS reasoning_effort TEXT NOT NULL DEFAULT '';
ALTER TABLE llm_usage_ledger ADD COLUMN IF NOT EXISTS queue_id TEXT NOT NULL DEFAULT '';

-- Ensure usage ledger carries forced RLS idempotently
ALTER TABLE llm_usage_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE llm_usage_ledger FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'llm_usage_ledger' AND policyname = 'tenant_isolation_llm_usage_ledger') THEN
        CREATE POLICY tenant_isolation_llm_usage_ledger ON llm_usage_ledger
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS llm_model_catalogue (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'tnt_primary',
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    context_length INTEGER NOT NULL DEFAULT 0,
    prompt_price_per_m DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    completion_price_per_m DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    is_free INTEGER NOT NULL DEFAULT 0,
    confidentiality_tier TEXT NOT NULL DEFAULT 'NON_CONFIDENTIAL',
    supported_parameters_json TEXT NOT NULL DEFAULT '[]',
    capabilities_json TEXT NOT NULL DEFAULT '{}',
    source_url TEXT NOT NULL DEFAULT '',
    checked_on TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    retired_at DOUBLE PRECISION,
    raw_metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at DOUBLE PRECISION NOT NULL,
    UNIQUE(tenant_id, provider, model_id)
);

CREATE INDEX IF NOT EXISTS idx_llm_model_catalogue_provider_status
    ON llm_model_catalogue(tenant_id, provider, status, is_free);

ALTER TABLE llm_model_catalogue ENABLE ROW LEVEL SECURITY;
ALTER TABLE llm_model_catalogue FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'llm_model_catalogue' AND policyname = 'tenant_isolation_llm_model_catalogue') THEN
        CREATE POLICY tenant_isolation_llm_model_catalogue ON llm_model_catalogue
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS llm_rate_limit_windows (
    tenant_id TEXT NOT NULL DEFAULT 'tnt_primary',
    api_key_hash TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'openrouter_free',
    rpm_window_start DOUBLE PRECISION NOT NULL,
    rpm_count INTEGER NOT NULL DEFAULT 0,
    rpm_limit INTEGER NOT NULL DEFAULT 20,
    day_key TEXT NOT NULL,
    daily_count INTEGER NOT NULL DEFAULT 0,
    daily_limit INTEGER NOT NULL DEFAULT 50,
    last_429_at DOUBLE PRECISION,
    retry_after_until DOUBLE PRECISION,
    updated_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant_id, api_key_hash)
);

ALTER TABLE llm_rate_limit_windows ENABLE ROW LEVEL SECURITY;
ALTER TABLE llm_rate_limit_windows FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'llm_rate_limit_windows' AND policyname = 'tenant_isolation_llm_rate_limit_windows') THEN
        CREATE POLICY tenant_isolation_llm_rate_limit_windows ON llm_rate_limit_windows
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS llm_deferred_queue (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'comp_primary',
    department_id TEXT,
    agent_id TEXT,
    user_id TEXT,
    task_class TEXT NOT NULL DEFAULT 'chat',
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'QUEUED',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    not_before DOUBLE PRECISION NOT NULL,
    last_error TEXT DEFAULT '',
    result_json TEXT DEFAULT '',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_llm_deferred_queue_tenant_status
    ON llm_deferred_queue(tenant_id, status, not_before);

ALTER TABLE llm_deferred_queue ENABLE ROW LEVEL SECURITY;
ALTER TABLE llm_deferred_queue FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'llm_deferred_queue' AND policyname = 'tenant_isolation_llm_deferred_queue') THEN
        CREATE POLICY tenant_isolation_llm_deferred_queue ON llm_deferred_queue
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS llm_model_eval_scores (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    task_class TEXT NOT NULL,
    score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    passed_tasks INTEGER NOT NULL DEFAULT 0,
    total_tasks INTEGER NOT NULL DEFAULT 0,
    avg_latency_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    source TEXT NOT NULL DEFAULT 'evals',
    evaluated_at DOUBLE PRECISION NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(tenant_id, provider, model_id, task_class)
);

CREATE INDEX IF NOT EXISTS idx_llm_model_eval_scores_lookup
    ON llm_model_eval_scores(tenant_id, task_class, score DESC);

ALTER TABLE llm_model_eval_scores ENABLE ROW LEVEL SECURITY;
ALTER TABLE llm_model_eval_scores FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'llm_model_eval_scores' AND policyname = 'tenant_isolation_llm_model_eval_scores') THEN
        CREATE POLICY tenant_isolation_llm_model_eval_scores ON llm_model_eval_scores
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;
