-- Rollback for 0054_killswitch_tenant_scope.sql
DROP INDEX IF EXISTS idx_ks_tenant_active;
ALTER TABLE IF EXISTS enterprise_killswitch_matrix DROP COLUMN IF EXISTS company_id;
ALTER TABLE IF EXISTS enterprise_killswitch_matrix DROP COLUMN IF EXISTS tenant_id;
