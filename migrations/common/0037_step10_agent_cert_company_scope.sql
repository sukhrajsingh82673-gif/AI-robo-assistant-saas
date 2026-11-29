-- Step 10 Additive Migration 0037 (Common): Company-Scoped Agent Certifications (Rule 19)

CREATE TABLE IF NOT EXISTS agent_company_certifications (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    certification_status TEXT NOT NULL DEFAULT 'UNCERTIFIED',
    qualification_task_id TEXT,
    test_records JSON NOT NULL DEFAULT '[]',
    certified_at REAL,
    certified_by TEXT,
    created_at REAL NOT NULL,
    UNIQUE(agent_id, tenant_id, company_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_company_certifications_scope
    ON agent_company_certifications(agent_id, tenant_id, company_id);
