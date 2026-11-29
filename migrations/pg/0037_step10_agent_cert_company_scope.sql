-- Step 10 Additive Migration 0037 (PG16 + RLS): Company-Scoped Agent Certifications (Rule 19)

CREATE TABLE IF NOT EXISTS agent_company_certifications (
    id VARCHAR(128) PRIMARY KEY,
    agent_id VARCHAR(128) NOT NULL,
    tenant_id VARCHAR(128) NOT NULL,
    company_id VARCHAR(128) NOT NULL,
    certification_status VARCHAR(32) NOT NULL DEFAULT 'UNCERTIFIED',
    qualification_task_id VARCHAR(128),
    test_records JSONB NOT NULL DEFAULT '[]'::jsonb,
    certified_at DOUBLE PRECISION,
    certified_by VARCHAR(128),
    created_at DOUBLE PRECISION NOT NULL,
    UNIQUE(agent_id, tenant_id, company_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_company_certifications_scope
    ON agent_company_certifications(agent_id, tenant_id, company_id);

ALTER TABLE agent_company_certifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_company_certifications FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    DROP POLICY IF EXISTS tenant_isolation_agent_company_certifications_10 ON agent_company_certifications;
    CREATE POLICY tenant_isolation_agent_company_certifications_10 ON agent_company_certifications
        FOR ALL
        USING (tenant_id = current_setting('zonata.tenant_id', true));
END $$;
