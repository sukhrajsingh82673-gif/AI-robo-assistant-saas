-- Step 10 Additive Migration 0036 (PG16 + RLS): Company Spend Budgets & Authority Spend Ledger

CREATE TABLE IF NOT EXISTS company_spend_budgets (
    budget_id VARCHAR(128) PRIMARY KEY,
    tenant_id VARCHAR(128) NOT NULL,
    company_id VARCHAR(128) NOT NULL,
    category VARCHAR(64) NOT NULL,
    allocated_minor_units BIGINT NOT NULL,
    spent_minor_units BIGINT NOT NULL DEFAULT 0,
    reserved_minor_units BIGINT NOT NULL DEFAULT 0,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    UNIQUE(tenant_id, company_id, category)
);

CREATE INDEX IF NOT EXISTS idx_company_spend_budgets_scope_10
    ON company_spend_budgets(tenant_id, company_id, category);

ALTER TABLE company_spend_budgets ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_spend_budgets FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    DROP POLICY IF EXISTS tenant_isolation_company_spend_budgets_10 ON company_spend_budgets;
    CREATE POLICY tenant_isolation_company_spend_budgets_10 ON company_spend_budgets
        FOR ALL
        USING (tenant_id = current_setting('zonata.tenant_id', true));
END $$;

CREATE TABLE IF NOT EXISTS authority_spend_ledger (
    id VARCHAR(128) PRIMARY KEY,
    tenant_id VARCHAR(128) NOT NULL,
    company_id VARCHAR(128) NOT NULL,
    principal_id VARCHAR(128) NOT NULL,
    period_start VARCHAR(16) NOT NULL,
    spent_minor_units BIGINT NOT NULL DEFAULT 0,
    updated_at DOUBLE PRECISION NOT NULL,
    UNIQUE(tenant_id, company_id, principal_id, period_start)
);

CREATE INDEX IF NOT EXISTS idx_authority_spend_scope_10
    ON authority_spend_ledger(tenant_id, company_id, principal_id, period_start);

ALTER TABLE authority_spend_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE authority_spend_ledger FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    DROP POLICY IF EXISTS tenant_isolation_authority_spend_ledger_10 ON authority_spend_ledger;
    CREATE POLICY tenant_isolation_authority_spend_ledger_10 ON authority_spend_ledger
        FOR ALL
        USING (tenant_id = current_setting('zonata.tenant_id', true));
END $$;
