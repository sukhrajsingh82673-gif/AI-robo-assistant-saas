-- Prompt 01 Hotfix: Standalone Company Export Jobs & Per-Tenant Daily Evolution Runs (PostgreSQL 16)

CREATE TABLE IF NOT EXISTS company_export_jobs (
    job_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'STANDALONE',
    status TEXT NOT NULL DEFAULT 'PENDING',
    export_ref TEXT,
    filename TEXT,
    content_type TEXT,
    export_sha256 TEXT,
    size_bytes INTEGER,
    file_count INTEGER NOT NULL DEFAULT 0,
    table_count INTEGER NOT NULL DEFAULT 0,
    error_detail TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    completed_at DOUBLE PRECISION,
    downloaded_at DOUBLE PRECISION,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_company_export_jobs_tenant
    ON company_export_jobs(tenant_id, company_id, created_at);

ALTER TABLE company_export_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_export_jobs FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'company_export_jobs' AND policyname = 'tenant_isolation_company_export_jobs'
    ) THEN
        CREATE POLICY tenant_isolation_company_export_jobs ON company_export_jobs
            FOR ALL
            USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS evolution_daily_tenant_runs (
    run_day TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    model_status TEXT NOT NULL DEFAULT 'NOT_CONFIGURED',
    status TEXT NOT NULL,
    proposed INTEGER NOT NULL DEFAULT 0,
    refused INTEGER NOT NULL DEFAULT 0,
    detail TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (run_day, tenant_id)
);

CREATE INDEX IF NOT EXISTS idx_evolution_daily_tenant_day
    ON evolution_daily_tenant_runs(tenant_id, run_day);

ALTER TABLE evolution_daily_tenant_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE evolution_daily_tenant_runs FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE tablename = 'evolution_daily_tenant_runs' AND policyname = 'tenant_isolation_evolution_daily_tenant_runs'
    ) THEN
        CREATE POLICY tenant_isolation_evolution_daily_tenant_runs ON evolution_daily_tenant_runs
            FOR ALL
            USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;
