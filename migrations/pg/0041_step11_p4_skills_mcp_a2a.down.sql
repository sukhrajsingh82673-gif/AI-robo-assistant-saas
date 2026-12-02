-- Rollback Step 11 Phase 4 Migration (PostgreSQL 16)
DO $$
BEGIN
    IF to_regclass('public.enterprise_secret_vault') IS NOT NULL THEN
        DROP POLICY IF EXISTS esv_tenant_isolation ON enterprise_secret_vault;
        CREATE POLICY esv_tenant_isolation ON enterprise_secret_vault
            FOR ALL
            USING (tenant_id = current_setting('app.current_tenant_id', true) AND (company_id = current_setting('app.current_company_id', true) OR current_setting('app.current_company_id', true) = ''))
            WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true) AND (company_id = current_setting('app.current_company_id', true) OR current_setting('app.current_company_id', true) = ''));
    END IF;
    IF to_regclass('public.enterprise_ephemeral_cookies') IS NOT NULL THEN
        DROP POLICY IF EXISTS eec_tenant_isolation ON enterprise_ephemeral_cookies;
        CREATE POLICY eec_tenant_isolation ON enterprise_ephemeral_cookies
            FOR ALL
            USING (tenant_id = current_setting('app.current_tenant_id', true) AND (company_id = current_setting('app.current_company_id', true) OR current_setting('app.current_company_id', true) = ''))
            WITH CHECK (tenant_id = current_setting('app.current_tenant_id', true) AND (company_id = current_setting('app.current_company_id', true) OR current_setting('app.current_company_id', true) = ''));
    END IF;
    IF to_regclass('public.mcp_server_registrations') IS NOT NULL THEN
        DROP POLICY IF EXISTS mcp_server_registrations_isolation_policy ON mcp_server_registrations;
        CREATE POLICY mcp_server_registrations_isolation_policy ON mcp_server_registrations
            AS RESTRICTIVE
            USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '') AND company_id = NULLIF(current_setting('app.current_company_id', true), ''))
            WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '') AND company_id = NULLIF(current_setting('app.current_company_id', true), ''));
    END IF;
    IF to_regclass('public.mcp_pinned_tools') IS NOT NULL THEN
        DROP POLICY IF EXISTS mcp_pinned_tools_isolation_policy ON mcp_pinned_tools;
        CREATE POLICY mcp_pinned_tools_isolation_policy ON mcp_pinned_tools
            AS RESTRICTIVE
            USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '') AND company_id = NULLIF(current_setting('app.current_company_id', true), ''))
            WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '') AND company_id = NULLIF(current_setting('app.current_company_id', true), ''));
    END IF;
END $$;

DROP POLICY IF EXISTS webhook_deliveries_tenant_isolation ON webhook_deliveries;
DROP POLICY IF EXISTS webhook_subscriptions_tenant_isolation ON webhook_subscriptions;
DROP POLICY IF EXISTS connector_handoff_sessions_tenant_isolation ON connector_handoff_sessions;
DROP POLICY IF EXISTS agent_skills_tenant_isolation ON agent_skills;
DROP TABLE IF EXISTS webhook_deliveries;
DROP TABLE IF EXISTS webhook_subscriptions;
DROP TABLE IF EXISTS connector_handoff_sessions;
DROP TABLE IF EXISTS agent_skills;
