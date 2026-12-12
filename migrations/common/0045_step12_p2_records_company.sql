-- Prompt 02: Records Folder System, Normalized Identity & Tenant Company Locks, Editable Company Profile (SQLite / Common)

CREATE TABLE IF NOT EXISTS record_folders (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'comp_primary',
    parent_id TEXT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'user',
    sort INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    deleted_at REAL
);

CREATE INDEX IF NOT EXISTS idx_record_folders_tenant_parent
    ON record_folders(tenant_id, company_id, parent_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_record_folders_sibling_unique
    ON record_folders(tenant_id, company_id, COALESCE(parent_id, ''), lower(name))
    WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS record_documents (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL DEFAULT 'comp_primary',
    folder_id TEXT NOT NULL,
    record_type TEXT NOT NULL,
    title TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    current_version INTEGER NOT NULL DEFAULT 1,
    retention_until REAL,
    classification TEXT NOT NULL DEFAULT 'INTERNAL',
    content_text TEXT DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'user',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    deleted_at REAL
);

CREATE INDEX IF NOT EXISTS idx_record_documents_folder
    ON record_documents(tenant_id, company_id, folder_id);

CREATE INDEX IF NOT EXISTS idx_record_documents_type
    ON record_documents(tenant_id, company_id, record_type);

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
    created_at REAL NOT NULL,
    UNIQUE(document_id, version)
);

CREATE INDEX IF NOT EXISTS idx_record_versions_doc
    ON record_versions(tenant_id, document_id, version);

CREATE TABLE IF NOT EXISTS user_normalized_emails (
    normalized_email TEXT PRIMARY KEY,
    user_id TEXT NOT NULL UNIQUE,
    tenant_id TEXT NOT NULL,
    raw_email TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS user_normalized_email_conflicts (
    normalized_email TEXT NOT NULL,
    canonical_user_id TEXT NOT NULL,
    colliding_user_id TEXT NOT NULL,
    raw_email TEXT NOT NULL,
    detected_at REAL NOT NULL,
    PRIMARY KEY (normalized_email, colliding_user_id)
);

WITH normalized_users AS (
    SELECT user_id, tenant_id, email, created_at,
        CASE
            WHEN lower(substr(email, instr(email, '@') + 1)) IN ('gmail.com', 'googlemail.com')
            THEN replace(
                CASE
                    WHEN instr(lower(substr(email, 1, instr(email, '@') - 1)), '+') > 0
                    THEN substr(lower(substr(email, 1, instr(email, '@') - 1)), 1,
                                instr(lower(substr(email, 1, instr(email, '@') - 1)), '+') - 1)
                    ELSE lower(substr(email, 1, instr(email, '@') - 1))
                END,
                '.', ''
            ) || '@gmail.com'
            ELSE lower(email)
        END AS normalized_email
    FROM users
    WHERE email IS NOT NULL AND trim(email) <> ''
),
canonical AS (
    SELECT normalized_email,
        COALESCE(
            (SELECT e.user_id FROM user_normalized_emails e
             WHERE e.normalized_email = normalized_users.normalized_email LIMIT 1),
            (SELECT n2.user_id FROM normalized_users n2
             WHERE n2.normalized_email = normalized_users.normalized_email
             ORDER BY n2.created_at ASC, n2.user_id ASC LIMIT 1)
        ) AS canonical_user_id
    FROM normalized_users
    GROUP BY normalized_email
)
INSERT OR IGNORE INTO user_normalized_emails
    (normalized_email, user_id, tenant_id, raw_email, created_at)
SELECT n.normalized_email, n.user_id, n.tenant_id, n.email, n.created_at
FROM normalized_users n
JOIN canonical c
  ON c.normalized_email = n.normalized_email AND c.canonical_user_id = n.user_id
WHERE NOT EXISTS (
    SELECT 1 FROM user_normalized_emails e WHERE e.normalized_email = n.normalized_email
);

WITH normalized_users AS (
    SELECT user_id, tenant_id, email, created_at,
        CASE
            WHEN lower(substr(email, instr(email, '@') + 1)) IN ('gmail.com', 'googlemail.com')
            THEN replace(
                CASE
                    WHEN instr(lower(substr(email, 1, instr(email, '@') - 1)), '+') > 0
                    THEN substr(lower(substr(email, 1, instr(email, '@') - 1)), 1,
                                instr(lower(substr(email, 1, instr(email, '@') - 1)), '+') - 1)
                    ELSE lower(substr(email, 1, instr(email, '@') - 1))
                END,
                '.', ''
            ) || '@gmail.com'
            ELSE lower(email)
        END AS normalized_email
    FROM users
    WHERE email IS NOT NULL AND trim(email) <> ''
),
canonical AS (
    SELECT normalized_email,
        COALESCE(
            (SELECT e.user_id FROM user_normalized_emails e
             WHERE e.normalized_email = normalized_users.normalized_email LIMIT 1),
            (SELECT n2.user_id FROM normalized_users n2
             WHERE n2.normalized_email = normalized_users.normalized_email
             ORDER BY n2.created_at ASC, n2.user_id ASC LIMIT 1)
        ) AS canonical_user_id
    FROM normalized_users
    GROUP BY normalized_email
)
INSERT OR IGNORE INTO user_normalized_email_conflicts
    (normalized_email, canonical_user_id, colliding_user_id, raw_email, detected_at)
SELECT n.normalized_email, c.canonical_user_id, n.user_id, n.email,
       CAST(strftime('%s', 'now') AS REAL)
FROM normalized_users n
JOIN canonical c ON c.normalized_email = n.normalized_email
WHERE n.user_id <> c.canonical_user_id;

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
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_auto_file_retry_status
    ON auto_file_retry_queue(status, created_at);

CREATE TABLE IF NOT EXISTS tenant_primary_company (
    tenant_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    set_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tenant_company_locks (
    tenant_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS company_profile_sections (
    company_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    legal_json TEXT NOT NULL DEFAULT '{}',
    updated_at REAL NOT NULL
);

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
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_company_licences_tenant
    ON company_licences(tenant_id, company_id, expiry_date);

CREATE TABLE IF NOT EXISTS company_locations (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL,
    location_type TEXT NOT NULL DEFAULT 'HEAD_OFFICE',
    contact TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS company_websites (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    url TEXT NOT NULL,
    purpose TEXT NOT NULL DEFAULT 'main_site',
    reachability_status TEXT NOT NULL DEFAULT 'UNCHECKED',
    http_status INTEGER,
    last_checked_at REAL,
    error_detail TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS company_social_accounts (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    handle TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    access_mode TEXT NOT NULL DEFAULT 'read_only',
    secret_ref TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS company_brand_assets (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    asset_kind TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    value_text TEXT NOT NULL DEFAULT '',
    record_document_id TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS company_tools (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    name TEXT NOT NULL,
    purpose TEXT NOT NULL DEFAULT '',
    owner TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    secret_ref TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS company_profile_history (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    section TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    field_name TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_company_profile_history_tenant
    ON company_profile_history(tenant_id, company_id, created_at);

CREATE TABLE IF NOT EXISTS company_ceo_events (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    changed_fields_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'PENDING_REPLAN',
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_company_ceo_events_tenant
    ON company_ceo_events(tenant_id, company_id, created_at);
