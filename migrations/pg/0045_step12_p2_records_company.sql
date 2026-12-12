-- Prompt 02: Records Folder System, Normalized Identity & Tenant Company Locks, Editable Company Profile (PostgreSQL 16)

ALTER TABLE users ADD COLUMN IF NOT EXISTS normalized_email TEXT;

CREATE TABLE IF NOT EXISTS record_folders (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'comp_primary',
    parent_id TEXT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'user',
    sort INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    deleted_at DOUBLE PRECISION
);

CREATE INDEX IF NOT EXISTS idx_record_folders_tenant_parent
    ON record_folders(tenant_id, company_id, parent_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_record_folders_sibling_unique
    ON record_folders(tenant_id, company_id, COALESCE(parent_id, ''), lower(name))
    WHERE deleted_at IS NULL;

ALTER TABLE record_folders ENABLE ROW LEVEL SECURITY;
ALTER TABLE record_folders FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'record_folders' AND policyname = 'tenant_isolation_record_folders') THEN
        CREATE POLICY tenant_isolation_record_folders ON record_folders
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS record_documents (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'comp_primary',
    folder_id TEXT NOT NULL,
    record_type TEXT NOT NULL,
    title TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    current_version INTEGER NOT NULL DEFAULT 1,
    retention_until DOUBLE PRECISION,
    classification TEXT NOT NULL DEFAULT 'INTERNAL',
    content_text TEXT DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'user',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL,
    deleted_at DOUBLE PRECISION
);

CREATE INDEX IF NOT EXISTS idx_record_documents_folder
    ON record_documents(tenant_id, company_id, folder_id);

CREATE INDEX IF NOT EXISTS idx_record_documents_type
    ON record_documents(tenant_id, company_id, record_type);

ALTER TABLE record_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE record_documents FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'record_documents' AND policyname = 'tenant_isolation_record_documents') THEN
        CREATE POLICY tenant_isolation_record_documents ON record_documents
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS record_versions (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    storage_key TEXT NOT NULL,
    storage_provider TEXT NOT NULL DEFAULT 'local',
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    mime TEXT NOT NULL DEFAULT 'application/octet-stream',
    filename TEXT NOT NULL DEFAULT '',
    uploaded_by TEXT NOT NULL DEFAULT 'user',
    created_at DOUBLE PRECISION NOT NULL,
    UNIQUE(document_id, version)
);

CREATE INDEX IF NOT EXISTS idx_record_versions_doc
    ON record_versions(tenant_id, document_id, version);

ALTER TABLE record_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE record_versions FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'record_versions' AND policyname = 'tenant_isolation_record_versions') THEN
        CREATE POLICY tenant_isolation_record_versions ON record_versions
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS user_normalized_emails (
    normalized_email TEXT PRIMARY KEY,
    user_id TEXT NOT NULL UNIQUE,
    tenant_id TEXT NOT NULL,
    raw_email TEXT NOT NULL,
    created_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE user_normalized_emails ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_normalized_emails FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'user_normalized_emails' AND policyname = 'tenant_isolation_user_normalized_emails') THEN
        CREATE POLICY tenant_isolation_user_normalized_emails ON user_normalized_emails
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS user_normalized_email_conflicts (
    normalized_email TEXT NOT NULL,
    canonical_user_id TEXT NOT NULL,
    colliding_user_id TEXT NOT NULL,
    raw_email TEXT NOT NULL,
    detected_at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (normalized_email, colliding_user_id)
);

WITH normalized_users AS (
    SELECT user_id, tenant_id, email, created_at,
        CASE
            WHEN lower(split_part(email, '@', 2)) IN ('gmail.com', 'googlemail.com')
            THEN replace(
                CASE
                    WHEN strpos(lower(split_part(email, '@', 1)), '+') > 0
                    THEN split_part(lower(split_part(email, '@', 1)), '+', 1)
                    ELSE lower(split_part(email, '@', 1))
                END,
                '.', ''
            ) || '@gmail.com'
            ELSE lower(email)
        END AS normalized_email
    FROM users
    WHERE email IS NOT NULL AND btrim(email) <> ''
),
canonical AS (
    SELECT DISTINCT ON (normalized_email)
        normalized_email,
        COALESCE(
            (SELECT e.user_id FROM user_normalized_emails e
             WHERE e.normalized_email = normalized_users.normalized_email LIMIT 1),
            user_id
        ) AS canonical_user_id
    FROM normalized_users
    ORDER BY normalized_email, created_at ASC, user_id ASC
)
INSERT INTO user_normalized_emails
    (normalized_email, user_id, tenant_id, raw_email, created_at)
SELECT n.normalized_email, n.user_id, n.tenant_id, n.email, n.created_at
FROM normalized_users n
JOIN canonical c
  ON c.normalized_email = n.normalized_email AND c.canonical_user_id = n.user_id
WHERE NOT EXISTS (
    SELECT 1 FROM user_normalized_emails e WHERE e.normalized_email = n.normalized_email
)
ON CONFLICT (normalized_email) DO NOTHING;

WITH normalized_users AS (
    SELECT user_id, tenant_id, email, created_at,
        CASE
            WHEN lower(split_part(email, '@', 2)) IN ('gmail.com', 'googlemail.com')
            THEN replace(
                CASE
                    WHEN strpos(lower(split_part(email, '@', 1)), '+') > 0
                    THEN split_part(lower(split_part(email, '@', 1)), '+', 1)
                    ELSE lower(split_part(email, '@', 1))
                END,
                '.', ''
            ) || '@gmail.com'
            ELSE lower(email)
        END AS normalized_email
    FROM users
    WHERE email IS NOT NULL AND btrim(email) <> ''
),
canonical AS (
    SELECT DISTINCT ON (normalized_email)
        normalized_email,
        COALESCE(
            (SELECT e.user_id FROM user_normalized_emails e
             WHERE e.normalized_email = normalized_users.normalized_email LIMIT 1),
            user_id
        ) AS canonical_user_id
    FROM normalized_users
    ORDER BY normalized_email, created_at ASC, user_id ASC
)
INSERT INTO user_normalized_email_conflicts
    (normalized_email, canonical_user_id, colliding_user_id, raw_email, detected_at)
SELECT n.normalized_email, c.canonical_user_id, n.user_id, n.email,
       EXTRACT(EPOCH FROM now())
FROM normalized_users n
JOIN canonical c ON c.normalized_email = n.normalized_email
WHERE n.user_id <> c.canonical_user_id
ON CONFLICT (normalized_email, colliding_user_id) DO NOTHING;

CREATE TABLE IF NOT EXISTS auto_file_retry_queue (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    system_folder_name TEXT NOT NULL,
    record_type TEXT NOT NULL,
    title TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    filename TEXT NOT NULL,
    created_by TEXT NOT NULL,
    content_base64 TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'PENDING',
    last_error TEXT NOT NULL DEFAULT '',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_auto_file_retry_status
    ON auto_file_retry_queue(status, created_at);

ALTER TABLE auto_file_retry_queue ENABLE ROW LEVEL SECURITY;
ALTER TABLE auto_file_retry_queue FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'auto_file_retry_queue' AND policyname = 'tenant_isolation_auto_file_retry_queue') THEN
        CREATE POLICY tenant_isolation_auto_file_retry_queue ON auto_file_retry_queue
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS tenant_primary_company (
    tenant_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    set_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE tenant_primary_company ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_primary_company FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'tenant_primary_company' AND policyname = 'tenant_isolation_tenant_primary_company') THEN
        CREATE POLICY tenant_isolation_tenant_primary_company ON tenant_primary_company
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS tenant_company_locks (
    tenant_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL UNIQUE,
    created_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE tenant_company_locks ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_company_locks FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'tenant_company_locks' AND policyname = 'tenant_isolation_tenant_company_locks') THEN
        CREATE POLICY tenant_isolation_tenant_company_locks ON tenant_company_locks
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS company_profile_sections (
    company_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    legal_json TEXT NOT NULL DEFAULT '{}',
    updated_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE company_profile_sections ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_profile_sections FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_profile_sections' AND policyname = 'tenant_isolation_company_profile_sections') THEN
        CREATE POLICY tenant_isolation_company_profile_sections ON company_profile_sections
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS company_licences (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    licence_type TEXT NOT NULL,
    number TEXT NOT NULL DEFAULT '',
    issuer TEXT NOT NULL DEFAULT '',
    issue_date TEXT NOT NULL DEFAULT '',
    expiry_date TEXT NOT NULL DEFAULT '',
    record_document_id TEXT,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    reminders_json TEXT NOT NULL DEFAULT '[]',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_company_licences_tenant
    ON company_licences(tenant_id, company_id, expiry_date);

ALTER TABLE company_licences ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_licences FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_licences' AND policyname = 'tenant_isolation_company_licences') THEN
        CREATE POLICY tenant_isolation_company_licences ON company_licences
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS company_locations (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL,
    location_type TEXT NOT NULL DEFAULT 'HEAD_OFFICE',
    contact TEXT NOT NULL DEFAULT '',
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE company_locations ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_locations FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_locations' AND policyname = 'tenant_isolation_company_locations') THEN
        CREATE POLICY tenant_isolation_company_locations ON company_locations
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS company_websites (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    url TEXT NOT NULL,
    purpose TEXT NOT NULL DEFAULT 'main_site',
    reachability_status TEXT NOT NULL DEFAULT 'UNCHECKED',
    http_status INTEGER,
    last_checked_at DOUBLE PRECISION,
    error_detail TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE company_websites ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_websites FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_websites' AND policyname = 'tenant_isolation_company_websites') THEN
        CREATE POLICY tenant_isolation_company_websites ON company_websites
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS company_social_accounts (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    handle TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    access_mode TEXT NOT NULL DEFAULT 'read_only',
    secret_ref TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE company_social_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_social_accounts FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_social_accounts' AND policyname = 'tenant_isolation_company_social_accounts') THEN
        CREATE POLICY tenant_isolation_company_social_accounts ON company_social_accounts
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS company_brand_assets (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    asset_kind TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    value_text TEXT NOT NULL DEFAULT '',
    record_document_id TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE company_brand_assets ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_brand_assets FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_brand_assets' AND policyname = 'tenant_isolation_company_brand_assets') THEN
        CREATE POLICY tenant_isolation_company_brand_assets ON company_brand_assets
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS company_tools (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    name TEXT NOT NULL,
    purpose TEXT NOT NULL DEFAULT '',
    owner TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    secret_ref TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    updated_at DOUBLE PRECISION NOT NULL
);

ALTER TABLE company_tools ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_tools FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_tools' AND policyname = 'tenant_isolation_company_tools') THEN
        CREATE POLICY tenant_isolation_company_tools ON company_tools
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS company_profile_history (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    section TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    field_name TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_company_profile_history_tenant
    ON company_profile_history(tenant_id, company_id, created_at);

ALTER TABLE company_profile_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_profile_history FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_profile_history' AND policyname = 'tenant_isolation_company_profile_history') THEN
        CREATE POLICY tenant_isolation_company_profile_history ON company_profile_history
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS company_ceo_events (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    changed_fields_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'PENDING_REPLAN',
    created_at DOUBLE PRECISION NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_company_ceo_events_tenant
    ON company_ceo_events(tenant_id, company_id, created_at);

ALTER TABLE company_ceo_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE company_ceo_events FORCE ROW LEVEL SECURITY;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE tablename = 'company_ceo_events' AND policyname = 'tenant_isolation_company_ceo_events') THEN
        CREATE POLICY tenant_isolation_company_ceo_events ON company_ceo_events
            FOR ALL USING (tenant_id = current_setting('zonata.tenant_id', true));
    END IF;
END $$;
