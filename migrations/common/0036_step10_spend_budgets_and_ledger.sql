-- Step 10 Additive Migration 0036 (Common SQLite/PG): Company Spend Budgets & Authority Spend Ledger

CREATE TABLE IF NOT EXISTS company_spend_budgets (
    budget_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    category TEXT NOT NULL,
    allocated_minor_units INTEGER NOT NULL,
    spent_minor_units INTEGER NOT NULL DEFAULT 0,
    reserved_minor_units INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(tenant_id, company_id, category)
);

CREATE INDEX IF NOT EXISTS idx_company_spend_budgets_scope_10
    ON company_spend_budgets(tenant_id, company_id, category);

CREATE TABLE IF NOT EXISTS authority_spend_ledger (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    principal_id TEXT NOT NULL,
    period_start TEXT NOT NULL,
    spent_minor_units INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    UNIQUE(tenant_id, company_id, principal_id, period_start)
);

CREATE INDEX IF NOT EXISTS idx_authority_spend_scope_10
    ON authority_spend_ledger(tenant_id, company_id, principal_id, period_start);
