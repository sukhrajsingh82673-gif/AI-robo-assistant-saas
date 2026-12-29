-- Step 2 Part B PR 2: Owner action permission levels, daily limits, email drafts (common / SQLite)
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
