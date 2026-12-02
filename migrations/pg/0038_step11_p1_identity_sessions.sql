-- Step 11 Phase 1 Additive Migration 0038 (PG16): Server Sessions, Passkeys, Verification, Invitations
-- Pre-auth credential/hash-lookup tables follow core PG schema 0001 (users/auth_credentials/auth_revoked_tokens):
-- tenant isolation is enforced strictly at application/query layer (tenant_id scoping & ownership checks)
-- because login/refresh/verify/passkey/invitation acceptance execute before tenant session binding.

ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at DOUBLE PRECISION;
ALTER TABLE users ADD COLUMN IF NOT EXISTS principal_type VARCHAR(64) NOT NULL DEFAULT 'HUMAN';
ALTER TABLE users ADD COLUMN IF NOT EXISTS require_verified_email INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS auth_sessions (
    session_id VARCHAR(128) PRIMARY KEY,
    user_id VARCHAR(128) NOT NULL,
    tenant_id VARCHAR(128) NOT NULL,
    company_id VARCHAR(128),
    current_token_id VARCHAR(128),
    refresh_token_hash VARCHAR(128) NOT NULL,
    previous_refresh_token_hash VARCHAR(128),
    refresh_family_id VARCHAR(128) NOT NULL,
    device_label TEXT,
    ip_address VARCHAR(128),
    user_agent TEXT,
    mfa_verified INTEGER NOT NULL DEFAULT 0,
    auth_method VARCHAR(64) NOT NULL DEFAULT 'password',
    status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
    created_at DOUBLE PRECISION NOT NULL,
    last_seen_at DOUBLE PRECISION NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL,
    revoked_at DOUBLE PRECISION
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_tenant_11 ON auth_sessions(user_id, tenant_id, status);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_refresh_11 ON auth_sessions(refresh_token_hash);

CREATE TABLE IF NOT EXISTS auth_token_owners (
    token_id VARCHAR(128) PRIMARY KEY,
    user_id VARCHAR(128) NOT NULL,
    tenant_id VARCHAR(128) NOT NULL,
    session_id VARCHAR(128),
    created_at DOUBLE PRECISION NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_token_owners_user_11 ON auth_token_owners(user_id, tenant_id);

CREATE TABLE IF NOT EXISTS auth_verification_tokens (
    token_hash VARCHAR(128) PRIMARY KEY,
    token_type VARCHAR(64) NOT NULL,
    user_id VARCHAR(128) NOT NULL,
    tenant_id VARCHAR(128) NOT NULL,
    email VARCHAR(255) NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL,
    used_at DOUBLE PRECISION,
    created_at DOUBLE PRECISION NOT NULL,
    correlation_id VARCHAR(64)
);
CREATE INDEX IF NOT EXISTS idx_auth_verif_user_11 ON auth_verification_tokens(user_id, token_type);

CREATE TABLE IF NOT EXISTS user_passkeys (
    credential_id VARCHAR(512) PRIMARY KEY,
    user_id VARCHAR(128) NOT NULL,
    tenant_id VARCHAR(128) NOT NULL,
    public_key_spki_b64 TEXT NOT NULL,
    sign_count BIGINT NOT NULL DEFAULT 0,
    algorithm INTEGER NOT NULL DEFAULT -7,
    rp_id VARCHAR(255) NOT NULL,
    label TEXT,
    created_at DOUBLE PRECISION NOT NULL,
    last_used_at DOUBLE PRECISION,
    revoked_at DOUBLE PRECISION
);
CREATE INDEX IF NOT EXISTS idx_user_passkeys_user_11 ON user_passkeys(user_id, tenant_id);

CREATE TABLE IF NOT EXISTS auth_webauthn_challenges (
    challenge_id VARCHAR(128) PRIMARY KEY,
    challenge_b64 TEXT NOT NULL,
    flow VARCHAR(32) NOT NULL,
    rp_id VARCHAR(255) NOT NULL,
    user_id VARCHAR(128),
    tenant_id VARCHAR(128),
    email VARCHAR(255),
    expires_at DOUBLE PRECISION NOT NULL,
    used_at DOUBLE PRECISION,
    created_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS tenant_invitations (
    invitation_id VARCHAR(128) PRIMARY KEY,
    tenant_id VARCHAR(128) NOT NULL,
    company_id VARCHAR(128),
    email VARCHAR(255) NOT NULL,
    role VARCHAR(64) NOT NULL,
    principal_type VARCHAR(64) NOT NULL DEFAULT 'HUMAN',
    invited_by_user_id VARCHAR(128) NOT NULL,
    token_hash VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
    expires_at DOUBLE PRECISION NOT NULL,
    accepted_at DOUBLE PRECISION,
    revoked_at DOUBLE PRECISION,
    created_at DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tenant_invitations_tenant_11 ON tenant_invitations(tenant_id, status);

CREATE TABLE IF NOT EXISTS oauth_state_nonces (
    state_hash VARCHAR(128) PRIMARY KEY,
    nonce VARCHAR(128) NOT NULL,
    redirect_after TEXT,
    expires_at DOUBLE PRECISION NOT NULL,
    used_at DOUBLE PRECISION,
    created_at DOUBLE PRECISION NOT NULL
);
