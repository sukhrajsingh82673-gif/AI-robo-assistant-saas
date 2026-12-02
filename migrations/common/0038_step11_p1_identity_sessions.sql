-- Step 11 Phase 1 Additive Migration 0038 (Common SQLite/PG): Server Sessions, Passkeys, Verification, Invitations, OAuth Nonces

CREATE TABLE IF NOT EXISTS auth_sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    company_id TEXT,
    current_token_id TEXT,
    refresh_token_hash TEXT NOT NULL,
    previous_refresh_token_hash TEXT,
    refresh_family_id TEXT NOT NULL,
    device_label TEXT,
    ip_address TEXT,
    user_agent TEXT,
    mfa_verified INTEGER NOT NULL DEFAULT 0,
    auth_method TEXT NOT NULL DEFAULT 'password',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    revoked_at REAL
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_tenant ON auth_sessions(user_id, tenant_id, status);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_refresh ON auth_sessions(refresh_token_hash);

CREATE TABLE IF NOT EXISTS auth_token_owners (
    token_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    session_id TEXT,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_token_owners_user ON auth_token_owners(user_id, tenant_id);

CREATE TABLE IF NOT EXISTS auth_verification_tokens (
    token_hash TEXT PRIMARY KEY,
    token_type TEXT NOT NULL,
    user_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    email TEXT NOT NULL,
    expires_at REAL NOT NULL,
    used_at REAL,
    created_at REAL NOT NULL,
    correlation_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_auth_verif_user ON auth_verification_tokens(user_id, token_type);

CREATE TABLE IF NOT EXISTS user_passkeys (
    credential_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    public_key_spki_b64 TEXT NOT NULL,
    sign_count INTEGER NOT NULL DEFAULT 0,
    algorithm INTEGER NOT NULL DEFAULT -7,
    rp_id TEXT NOT NULL,
    label TEXT,
    created_at REAL NOT NULL,
    last_used_at REAL,
    revoked_at REAL
);
CREATE INDEX IF NOT EXISTS idx_user_passkeys_user ON user_passkeys(user_id, tenant_id);

CREATE TABLE IF NOT EXISTS auth_webauthn_challenges (
    challenge_id TEXT PRIMARY KEY,
    challenge_b64 TEXT NOT NULL,
    flow TEXT NOT NULL,
    rp_id TEXT NOT NULL,
    user_id TEXT,
    tenant_id TEXT,
    email TEXT,
    expires_at REAL NOT NULL,
    used_at REAL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tenant_invitations (
    invitation_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    company_id TEXT,
    email TEXT NOT NULL,
    role TEXT NOT NULL,
    principal_type TEXT NOT NULL DEFAULT 'HUMAN',
    invited_by_user_id TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    expires_at REAL NOT NULL,
    accepted_at REAL,
    revoked_at REAL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tenant_invitations_tenant ON tenant_invitations(tenant_id, status);

CREATE TABLE IF NOT EXISTS oauth_state_nonces (
    state_hash TEXT PRIMARY KEY,
    nonce TEXT NOT NULL,
    redirect_after TEXT,
    expires_at REAL NOT NULL,
    used_at REAL,
    created_at REAL NOT NULL
);
