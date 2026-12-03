-- Step 11 Phase 3: Additive Migration for Host Replay Nonces & Assistant Undo/Memory Sources (SQLite / Common)

CREATE TABLE IF NOT EXISTS host_seen_nonces (
    nonce TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT 'tnt_primary',
    session_id TEXT NOT NULL,
    seen_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS assistant_memory (
    memory_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT,
    user_id TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'PERSONAL',
    content TEXT NOT NULL,
    source_session_id TEXT,
    source_ref TEXT,
    source_url TEXT,
    confidence REAL DEFAULT 1.0,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assistant_memory_user ON assistant_memory(tenant_id, user_id, created_at);

CREATE TABLE IF NOT EXISTS assistant_undo_snapshots (
    undo_token TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT,
    user_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    previous_state_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    undone_at REAL
);

CREATE INDEX IF NOT EXISTS idx_assistant_undo_user ON assistant_undo_snapshots(tenant_id, user_id, created_at);
