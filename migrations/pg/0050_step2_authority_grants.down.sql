-- Rollback for 0050_step2_authority_grants.sql
DROP POLICY IF EXISTS tenant_isolation_authority_grants ON authority_grants;
DROP TABLE IF EXISTS authority_grants;
