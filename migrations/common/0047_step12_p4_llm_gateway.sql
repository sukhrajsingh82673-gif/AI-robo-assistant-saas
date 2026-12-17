-- Prompt 04: LLM Gateway live catalogue, per-key rate limits, deferred queue, eval scores & thinking ledger columns

CREATE TABLE IF NOT EXISTS llm_model_catalogue (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'tnt_primary',
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    context_length INTEGER NOT NULL DEFAULT 0,
    prompt_price_per_m REAL NOT NULL DEFAULT 0.0,
    completion_price_per_m REAL NOT NULL DEFAULT 0.0,
    is_free INTEGER NOT NULL DEFAULT 0,
    confidentiality_tier TEXT NOT NULL DEFAULT 'NON_CONFIDENTIAL',
    supported_parameters_json TEXT NOT NULL DEFAULT '[]',
    capabilities_json TEXT NOT NULL DEFAULT '{}',
    source_url TEXT NOT NULL DEFAULT '',
    checked_on TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    retired_at REAL,
    raw_metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at REAL NOT NULL,
    UNIQUE(tenant_id, provider, model_id)
);

CREATE INDEX IF NOT EXISTS idx_llm_model_catalogue_provider_status
    ON llm_model_catalogue(tenant_id, provider, status, is_free);

CREATE TABLE IF NOT EXISTS llm_rate_limit_windows (
    tenant_id TEXT NOT NULL DEFAULT 'tnt_primary',
    api_key_hash TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'openrouter_free',
    rpm_window_start REAL NOT NULL,
    rpm_count INTEGER NOT NULL DEFAULT 0,
    rpm_limit INTEGER NOT NULL DEFAULT 20,
    day_key TEXT NOT NULL,
    daily_count INTEGER NOT NULL DEFAULT 0,
    daily_limit INTEGER NOT NULL DEFAULT 50,
    last_429_at REAL,
    retry_after_until REAL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (tenant_id, api_key_hash)
);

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
    not_before REAL NOT NULL,
    last_error TEXT DEFAULT '',
    result_json TEXT DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_llm_deferred_queue_tenant_status
    ON llm_deferred_queue(tenant_id, status, not_before);

CREATE TABLE IF NOT EXISTS llm_model_eval_scores (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    task_class TEXT NOT NULL,
    score REAL NOT NULL DEFAULT 0.0,
    passed_tasks INTEGER NOT NULL DEFAULT 0,
    total_tasks INTEGER NOT NULL DEFAULT 0,
    avg_latency_ms REAL NOT NULL DEFAULT 0.0,
    source TEXT NOT NULL DEFAULT 'evals',
    evaluated_at REAL NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(tenant_id, provider, model_id, task_class)
);

CREATE INDEX IF NOT EXISTS idx_llm_model_eval_scores_lookup
    ON llm_model_eval_scores(tenant_id, task_class, score DESC);
