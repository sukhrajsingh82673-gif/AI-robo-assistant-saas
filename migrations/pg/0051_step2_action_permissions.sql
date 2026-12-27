-- Step 2 Part B PR 2: Owner action permission levels, daily limits, email drafts, and approval summaries (PG16 + forced RLS)
CREATE TABLE IF NOT EXISTS action_permission_policies (
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    action_class TEXT NOT NULL,
    tier INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    daily_limit INTEGER,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant_id, company_id, action_class)
);

CREATE TABLE IF NOT EXISTS action_permission_usage (
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    action_class TEXT NOT NULL,
    utc_day TEXT NOT NULL,
    used_count INTEGER NOT NULL DEFAULT 0,
    updated_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (tenant_id, company_id, action_class, utc_day)
);

CREATE TABLE IF NOT EXISTS email_drafts (
    draft_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    approval_id TEXT NOT NULL,
    requester_id TEXT NOT NULL,
    to_json TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    body_sha256 TEXT NOT NULL,
    from_addr TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'DRAFT',
    message_id TEXT,
    sent_at DOUBLE PRECISION,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_email_drafts_tenant_approval
    ON email_drafts(tenant_id, company_id, approval_id);

DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['action_permission_policies', 'action_permission_usage', 'email_drafts'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', tbl);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', tbl);
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE tablename = tbl AND policyname = 'tenant_isolation_' || tbl
        ) THEN
            EXECUTE format(
                'CREATE POLICY %I ON %I FOR ALL USING (tenant_id = current_setting(''zonata.tenant_id'', true))',
                'tenant_isolation_' || tbl, tbl
            );
        END IF;
    END LOOP;
END $$;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'action_approvals'
    ) THEN
        ALTER TABLE action_approvals ADD COLUMN IF NOT EXISTS summary_what TEXT;
        ALTER TABLE action_approvals ADD COLUMN IF NOT EXISTS summary_to_whom TEXT;
        ALTER TABLE action_approvals ADD COLUMN IF NOT EXISTS summary_amount_minor_units BIGINT;
        ALTER TABLE action_approvals ADD COLUMN IF NOT EXISTS summary_currency TEXT;
    END IF;
END $$;
