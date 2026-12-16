DROP POLICY IF EXISTS tenant_isolation_llm_model_eval_scores ON llm_model_eval_scores;
DROP TABLE IF EXISTS llm_model_eval_scores;

DROP POLICY IF EXISTS tenant_isolation_llm_deferred_queue ON llm_deferred_queue;
DROP TABLE IF EXISTS llm_deferred_queue;

DROP TABLE IF EXISTS llm_rate_limit_windows;
DROP TABLE IF EXISTS llm_model_catalogue;

ALTER TABLE llm_usage_ledger DROP COLUMN IF EXISTS queue_id;
ALTER TABLE llm_usage_ledger DROP COLUMN IF EXISTS reasoning_effort;
ALTER TABLE llm_usage_ledger DROP COLUMN IF EXISTS thinking_budget;
ALTER TABLE llm_usage_ledger DROP COLUMN IF EXISTS thinking_tokens;
