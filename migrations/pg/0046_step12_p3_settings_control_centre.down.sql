-- Prompt 03 / 03b Rollback (PostgreSQL 16)

DROP POLICY IF EXISTS tenant_isolation_llm_usage_ledger ON llm_usage_ledger;
DROP POLICY IF EXISTS tenant_isolation_settings_user_migration_state ON settings_user_migration_state;
DROP POLICY IF EXISTS tenant_isolation_settings_values ON settings_values;
DROP POLICY IF EXISTS tenant_isolation_settings_audit ON settings_audit;
DROP POLICY IF EXISTS tenant_isolation_secrets ON secrets;
DROP POLICY IF EXISTS tenant_isolation_settings_presets ON settings_presets;
DROP POLICY IF EXISTS tenant_isolation_user_company_roles ON user_company_roles;
DROP POLICY IF EXISTS tenant_isolation_settings_approvals ON settings_approvals;
DROP POLICY IF EXISTS tenant_isolation_settings_revision ON settings_revision;

DROP TABLE IF EXISTS settings_user_migration_state;
DROP TABLE IF EXISTS llm_usage_ledger;
