-- Prompt 01 Hotfix: Standalone Company Export Jobs & Per-Tenant Daily Evolution Runs (SQLite / Common)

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
    created_at REAL NOT NULL,
    completed_at REAL,
    downloaded_at REAL,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_company_export_jobs_tenant
    ON company_export_jobs(tenant_id, company_id, created_at);

CREATE TABLE IF NOT EXISTS evolution_daily_tenant_runs (
    run_day TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    model_status TEXT NOT NULL DEFAULT 'NOT_CONFIGURED',
    status TEXT NOT NULL,
    proposed INTEGER NOT NULL DEFAULT 0,
    refused INTEGER NOT NULL DEFAULT 0,
    detail TEXT,
    created_at REAL NOT NULL,
    PRIMARY KEY (run_day, tenant_id)
);

CREATE INDEX IF NOT EXISTS idx_evolution_daily_tenant_day
    ON evolution_daily_tenant_runs(tenant_id, run_day);
