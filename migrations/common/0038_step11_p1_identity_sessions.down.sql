-- Step 11 Phase 1 Rollback 0038 (Common SQLite/PG)
DROP TABLE IF EXISTS oauth_state_nonces;
DROP TABLE IF EXISTS tenant_invitations;
DROP TABLE IF EXISTS auth_webauthn_challenges;
DROP TABLE IF EXISTS user_passkeys;
DROP TABLE IF EXISTS auth_verification_tokens;
DROP TABLE IF EXISTS auth_token_owners;
DROP TABLE IF EXISTS auth_sessions;
