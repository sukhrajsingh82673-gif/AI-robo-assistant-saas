-- Rollback Prompt 02 (PostgreSQL 16)

DROP POLICY IF EXISTS tenant_isolation_company_ceo_events ON company_ceo_events;
DROP TABLE IF EXISTS company_ceo_events;

DROP POLICY IF EXISTS tenant_isolation_company_profile_history ON company_profile_history;
DROP TABLE IF EXISTS company_profile_history;

DROP POLICY IF EXISTS tenant_isolation_company_tools ON company_tools;
DROP TABLE IF EXISTS company_tools;

DROP POLICY IF EXISTS tenant_isolation_company_brand_assets ON company_brand_assets;
DROP TABLE IF EXISTS company_brand_assets;

DROP POLICY IF EXISTS tenant_isolation_company_social_accounts ON company_social_accounts;
DROP TABLE IF EXISTS company_social_accounts;

DROP POLICY IF EXISTS tenant_isolation_company_websites ON company_websites;
DROP TABLE IF EXISTS company_websites;

DROP POLICY IF EXISTS tenant_isolation_company_locations ON company_locations;
DROP TABLE IF EXISTS company_locations;

DROP POLICY IF EXISTS tenant_isolation_company_licences ON company_licences;
DROP TABLE IF EXISTS company_licences;

DROP POLICY IF EXISTS tenant_isolation_company_profile_sections ON company_profile_sections;
DROP TABLE IF EXISTS company_profile_sections;

DROP POLICY IF EXISTS tenant_isolation_tenant_company_locks ON tenant_company_locks;
DROP TABLE IF EXISTS tenant_company_locks;

DROP POLICY IF EXISTS tenant_isolation_user_normalized_emails ON user_normalized_emails;
DROP TABLE IF EXISTS user_normalized_emails;

DROP POLICY IF EXISTS tenant_isolation_record_versions ON record_versions;
DROP TABLE IF EXISTS record_versions;

DROP POLICY IF EXISTS tenant_isolation_record_documents ON record_documents;
DROP TABLE IF EXISTS record_documents;

DROP POLICY IF EXISTS tenant_isolation_record_folders ON record_folders;
DROP TABLE IF EXISTS record_folders;

ALTER TABLE users DROP COLUMN IF EXISTS normalized_email;
