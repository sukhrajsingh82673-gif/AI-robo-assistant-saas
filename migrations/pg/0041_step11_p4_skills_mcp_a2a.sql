-- Step 11 Phase 4: Additive Migration for Open Agent Skills, Connector Handoff & MCP Events Webhooks (PostgreSQL 16)

CREATE TABLE IF NOT EXISTS agent_skills (
    skill_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '1.0.0',
    source TEXT NOT NULL DEFAULT 'local',
    commit_sha TEXT,
    license TEXT NOT NULL,
    scripts_json TEXT NOT NULL DEFAULT '[]',
    permissions_json TEXT NOT NULL DEFAULT '{}',
    evaluation_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    content_sha256 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    skill_path TEXT,
    body_markdown TEXT NOT NULL DEFAULT '',
    sop_category TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    UNIQUE (tenant_id, company_id, name)
);

CREATE INDEX IF NOT EXISTS idx_agent_skills_scope ON agent_skills(tenant_id, company_id, status);

CREATE TABLE IF NOT EXISTS connector_handoff_sessions (
    handoff_token TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'default',
    connector_id TEXT NOT NULL,
    owner_user_id TEXT NOT NULL,
    provider_name TEXT NOT NULL,
    openapi_url TEXT,
    scopes_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'AWAITING_OWNER_CREDENTIALS',
    expires_at DOUBLE PRECISION NOT NULL,
    completed_at DOUBLE PRECISION,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_connector_handoff_scope ON connector_handoff_sessions(tenant_id, company_id, status);

CREATE TABLE IF NOT EXISTS webhook_subscriptions (
    webhook_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'default',
    target_url TEXT NOT NULL,
    events_json TEXT NOT NULL DEFAULT '["*"]',
    secret_ciphertext TEXT NOT NULL,
    previous_secret_ciphertext TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_by TEXT NOT NULL,
    expires_at DOUBLE PRECISION,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_webhook_subs_scope ON webhook_subscriptions(tenant_id, company_id, status);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    delivery_id TEXT PRIMARY KEY,
    webhook_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'default',
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    attempts INTEGER NOT NULL DEFAULT 0,
    http_status INTEGER,
    last_error TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    delivered_at DOUBLE PRECISION
);

CREATE INDEX IF NOT EXISTS idx_webhook_deliv_scope ON webhook_deliveries(tenant_id, webhook_id, status);

ALTER TABLE agent_skills ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_skills FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS agent_skills_tenant_isolation ON agent_skills;
CREATE POLICY agent_skills_tenant_isolation ON agent_skills
    USING (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''))
    WITH CHECK (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''));

ALTER TABLE connector_handoff_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE connector_handoff_sessions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS connector_handoff_sessions_tenant_isolation ON connector_handoff_sessions;
CREATE POLICY connector_handoff_sessions_tenant_isolation ON connector_handoff_sessions
    USING (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''))
    WITH CHECK (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''));

ALTER TABLE webhook_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE webhook_subscriptions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS webhook_subscriptions_tenant_isolation ON webhook_subscriptions;
CREATE POLICY webhook_subscriptions_tenant_isolation ON webhook_subscriptions
    USING (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''))
    WITH CHECK (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''));

ALTER TABLE webhook_deliveries ENABLE ROW LEVEL SECURITY;
ALTER TABLE webhook_deliveries FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS webhook_deliveries_tenant_isolation ON webhook_deliveries;
CREATE POLICY webhook_deliveries_tenant_isolation ON webhook_deliveries
    USING (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''))
    WITH CHECK (tenant_id = NULLIF(current_setting('zonata.tenant_id', true), ''));

-- Align legacy pg/0030 and pg/0033 RLS policies to recognize standard zonata.tenant_id GUC while preserving company_id scoping
DO $$
BEGIN
    IF to_regclass('public.enterprise_secret_vault') IS NOT NULL THEN
        DROP POLICY IF EXISTS esv_tenant_isolation ON enterprise_secret_vault;
        DROP POLICY IF EXISTS secret_vault_tenant_isolation ON enterprise_secret_vault;
        CREATE POLICY esv_tenant_isolation ON enterprise_secret_vault
            FOR ALL
            USING (
                tenant_id = COALESCE(NULLIF(current_setting('zonata.tenant_id', true), ''), NULLIF(current_setting('app.current_tenant_id', true), ''))
                AND (
                    company_id = COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''))
                    OR COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''), '') = ''
                )
            )
            WITH CHECK (
                tenant_id = COALESCE(NULLIF(current_setting('zonata.tenant_id', true), ''), NULLIF(current_setting('app.current_tenant_id', true), ''))
                AND (
                    company_id = COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''))
                    OR COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''), '') = ''
                )
            );
    END IF;
    IF to_regclass('public.enterprise_ephemeral_cookies') IS NOT NULL THEN
        DROP POLICY IF EXISTS eec_tenant_isolation ON enterprise_ephemeral_cookies;
        DROP POLICY IF EXISTS ephemeral_cookies_tenant_isolation ON enterprise_ephemeral_cookies;
        CREATE POLICY eec_tenant_isolation ON enterprise_ephemeral_cookies
            FOR ALL
            USING (
                tenant_id = COALESCE(NULLIF(current_setting('zonata.tenant_id', true), ''), NULLIF(current_setting('app.current_tenant_id', true), ''))
                AND (
                    company_id = COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''))
                    OR COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''), '') = ''
                )
            )
            WITH CHECK (
                tenant_id = COALESCE(NULLIF(current_setting('zonata.tenant_id', true), ''), NULLIF(current_setting('app.current_tenant_id', true), ''))
                AND (
                    company_id = COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''))
                    OR COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''), '') = ''
                )
            );
    END IF;
    IF to_regclass('public.mcp_server_registrations') IS NOT NULL THEN
        DROP POLICY IF EXISTS mcp_server_registrations_isolation_policy ON mcp_server_registrations;
        DROP POLICY IF EXISTS mcp_server_tenant_isolation ON mcp_server_registrations;
        CREATE POLICY mcp_server_registrations_isolation_policy ON mcp_server_registrations
            AS RESTRICTIVE
            USING (
                tenant_id = COALESCE(NULLIF(current_setting('zonata.tenant_id', true), ''), NULLIF(current_setting('app.current_tenant_id', true), ''))
                AND company_id = COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''))
            )
            WITH CHECK (
                tenant_id = COALESCE(NULLIF(current_setting('zonata.tenant_id', true), ''), NULLIF(current_setting('app.current_tenant_id', true), ''))
                AND company_id = COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''))
            );
    END IF;
    IF to_regclass('public.mcp_pinned_tools') IS NOT NULL THEN
        DROP POLICY IF EXISTS mcp_pinned_tools_isolation_policy ON mcp_pinned_tools;
        DROP POLICY IF EXISTS mcp_tool_tenant_isolation ON mcp_pinned_tools;
        CREATE POLICY mcp_pinned_tools_isolation_policy ON mcp_pinned_tools
            AS RESTRICTIVE
            USING (
                tenant_id = COALESCE(NULLIF(current_setting('zonata.tenant_id', true), ''), NULLIF(current_setting('app.current_tenant_id', true), ''))
                AND company_id = COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''))
            )
            WITH CHECK (
                tenant_id = COALESCE(NULLIF(current_setting('zonata.tenant_id', true), ''), NULLIF(current_setting('app.current_tenant_id', true), ''))
                AND company_id = COALESCE(NULLIF(current_setting('zonata.company_id', true), ''), NULLIF(current_setting('app.current_company_id', true), ''))
            );
    END IF;
END $$;
