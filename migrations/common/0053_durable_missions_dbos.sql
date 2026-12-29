-- Common SQLite/PG reference schema for 0053_durable_missions_dbos.sql
CREATE TABLE IF NOT EXISTS durable_missions (
    mission_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT '',
    objective TEXT NOT NULL,
    requester_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 5,
    budget_minor BIGINT NOT NULL DEFAULT 0,
    deadline_at DOUBLE PRECISION,
    dependencies_json TEXT NOT NULL DEFAULT '[]',
    policy_state TEXT NOT NULL DEFAULT 'PENDING',
    execution_state TEXT NOT NULL DEFAULT 'QUEUED',
    current_step TEXT NOT NULL DEFAULT 'QUEUED',
    workflow_id TEXT,
    workflow_engine TEXT NOT NULL DEFAULT 'durable_relational',
    research_summary TEXT,
    draft_id TEXT,
    approval_id TEXT,
    verification_state TEXT NOT NULL DEFAULT 'UNVERIFIED',
    evidence_ids_json TEXT NOT NULL DEFAULT '[]',
    outcome_json TEXT,
    failure_class TEXT,
    error_message TEXT,
    to_json TEXT NOT NULL DEFAULT '[]',
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    use_adk_team INTEGER NOT NULL DEFAULT 0,
    langgraph_thread_id TEXT,
    adk_session_id TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS durable_mission_steps (
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT NOT NULL,
    mission_id TEXT NOT NULL,
    step_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    result_json TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 1,
    evidence_id TEXT,
    started_at DOUBLE PRECISION NOT NULL,
    completed_at DOUBLE PRECISION,
    PRIMARY KEY (tenant_id, company_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS durable_mission_leases (
    mission_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT '',
    holder_id TEXT NOT NULL,
    version BIGINT NOT NULL DEFAULT 1,
    expires_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);
