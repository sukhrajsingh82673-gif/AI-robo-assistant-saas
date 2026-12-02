# ZONATA Step 11 Phase 1 — Single Identity Authority Decision

- **Status:** Adopted (`core/auth.py` + `core/identity_gateway.py`)
- **Date:** `2026-12-01`
- **Governing Rules:** Step 11 Section 5.1, Rule 4 (One Authority / No Duplicate Implementation), Rule 12 (Zero-Cost First)

## 1. Decision

**`core/auth.py`** (`UserManager`, `TenantManager`, `SessionManager`, `VerificationTokenManager`, `PasskeyManager`, `InvitationManager`, `TokenRevocationStore`, `RateLimiter`, `AuthorizationEnforcer`) paired with **`core/identity_gateway.py`** (principal directory for `HUMAN` vs `AI_EMPLOYEE` / `AGENT_RUNTIME` / `SERVICE`) is the **single sovereign Identity and Session Authority** for ZONATA.

`core/keycloak_idp.py` is **not** selected as the runtime authority for self-serve / company SaaS authentication because:
1. It is an optional enterprise OIDC adapter rather than a DB-backed multi-tenant password/passkey/session authority.
2. Deploying Keycloak adds heavy JVM container cost, whereas `core/auth.py` runs natively on Python + PostgreSQL/SQLite (`$0` infra cost) and already backs all RBAC, `user_two_step` TOTP, tenant isolation, and Evidence Ledger actors.

## 2. Routing & Bypass Elimination

Per Step 11 Rule 4, competing or unverified auth paths were consolidated into `core/auth.py`:
- **`core/production_api.py` (`POST /api/auth/token`):** Eliminated passwordless token minting (`if user_row:` without password verification); now delegates credential checks directly to `UserManager.authenticate_user(...)`.
- **`core/keycloak_idp.py`:** Strict identity mode (`ZONATA_STRICT_IDENTITY=1` or `staging`/`production`) delegates token verification first to `UserManager.verify_token(...)` and otherwise enforces HMAC-SHA256 JWT signatures, rejecting unsigned base64 payloads. `revoke_session` and `offboard_user` now propagate revocations into `TokenRevocationStore` and `SessionManager`.
- **Google OAuth (`/api/auth/oauth/google/*`):** Validates single-use HttpOnly CSRF `state` (`OAuthStateManager`), enforces verified email, mints server sessions (`SessionManager.create_session`), and sets `HttpOnly` cookies rather than leaking bearer tokens in query parameters.
- **`web/app.js` & `web/ura_shell.js`:** Migrated from `localStorage` bearer tokens to `HttpOnly` access/refresh cookies + HMAC-bound CSRF (`X-CSRF-Token`), with one-time migration cleanup of legacy `localStorage` tokens and server-side `/api/auth/logout` / `/api/auth/logout-all`.
