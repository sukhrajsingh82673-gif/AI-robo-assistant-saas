-- Rollback Prompt 01 Hotfix (PostgreSQL 16)

DROP POLICY IF EXISTS tenant_isolation_evolution_daily_tenant_runs ON evolution_daily_tenant_runs;
DROP TABLE IF EXISTS evolution_daily_tenant_runs;

DROP POLICY IF EXISTS tenant_isolation_company_export_jobs ON company_export_jobs;
DROP TABLE IF EXISTS company_export_jobs;
