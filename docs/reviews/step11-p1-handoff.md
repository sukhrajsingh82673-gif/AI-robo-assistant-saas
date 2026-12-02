# OpenCode Supervisor Handoff — Step 11 Phase 1 (Sign Up, Log In, Log Out & People)

- **Role:** Antigravity (BUILDER)
- **Branch:** `step11-operational-autonomy` (base commit `main` `1e07817`; Phase 0 commit `2859d11`)
- **Date:** `2026-12-02`
- **Status:** Phase 1 build and internal security re-audit (`PASS`) complete locally; external OpenCode Supervisor review (`docs/reviews/step11-p1-review.md`) and Owner signatures (`fix-010`, `fix-011`) remain pending.

---

## 1. Preservation Result

- **Steps 1–9 (`PreservationEngine` + `tests/test_step6_preservation_contract.py`, `test_preservation_step7.py`–`test_preservation_step9.py`):** **PASS** (after resealing `STEP1-5..9_BASELINE.json` via `scripts/reseal_baselines_for_fix_lane.py` for `fix-010` and `fix-011`).
- **Step 10 (`tests/test_preservation_step10.py`, `test_step10a_gap_register.py`, `test_step10b_fix_lane.py`):** Pre-signoff structural checks **PASS**; strict signature check (`scripts/check_fix_lane.py`) intentionally returns `EXIT 1` awaiting external OpenCode + Owner signatures.
- **Rule 25 & Rule 34 linters (`scripts/anti_evasion_linter.py`, `scripts/anti_bypass_linter.py`):** `[PASS]` zero violations.

---

## 2. What Changed & What Is Live vs Sandbox / Missing

### Authority & Rule 85 Fix Requests
- **Single Identity Authority Decision:** [`docs/reports/STEP11_P1_IDENTITY_AUTHORITY.md`](../reports/STEP11_P1_IDENTITY_AUTHORITY.md) selects [`core/auth.py`](../../core/auth.py) (`UserManager`, `SessionManager`, `PasskeyManager`, `VerificationTokenManager`, `InvitationManager`, `TokenRevocationStore`, `RateLimiter`) + [`core/identity_gateway.py`](../../core/identity_gateway.py) as the single sovereign authority.
- **Backend Security & Identity Fix Request:** [`security/fix_requests/fix-010.md`](../../security/fix_requests/fix-010.md) covering [`core/db.py`](../../core/db.py), [`core/auth.py`](../../core/auth.py), [`core/keycloak_idp.py`](../../core/keycloak_idp.py), [`core/production_api.py`](../../core/production_api.py), and [`api_server.py`](../../api_server.py).
- **Web UI Cookie/CSRF/Auth Fix Request:** [`security/fix_requests/fix-011.md`](../../security/fix_requests/fix-011.md) covering [`web/app.js`](../../web/app.js), [`web/ura_shell.js`](../../web/ura_shell.js), [`web/styles.css`](../../web/styles.css), [`web/company_setup_create.js`](../../web/company_setup_create.js), and [`web/ura_settings.js`](../../web/ura_settings.js).

### Key Phase 1 Capabilities Implemented
1. **Unverified Bypass Elimination:** Closed passwordless `/api/auth/token` minting in [`core/production_api.py`](../../core/production_api.py) (enforces `UserManager.authenticate_user`, `TwoStepService`, `SessionManager.create_session`, constant-time bootstrap comparison, staging/strict lockout, and safe correlation-ID errors). Hardened [`core/keycloak_idp.py`](../../core/keycloak_idp.py) under strict/staging/production mode (`hmac` JWT + required `exp`, safe error strings, revocation sync).
2. **Server Sessions, Short Access + Rotating Refresh + HttpOnly Cookies + CSRF:** Added `auth_sessions`, `auth_token_owners`, `auth_verification_tokens`, `user_passkeys`, `auth_webauthn_challenges`, `tenant_invitations`, `oauth_state_nonces` in additive migration [`migrations/pg/0038_step11_p1_identity_sessions.sql`](../../migrations/pg/0038_step11_p1_identity_sessions.sql) / [`migrations/common/0038_step11_p1_identity_sessions.sql`](../../migrations/common/0038_step11_p1_identity_sessions.sql) (with tested `.down.sql` rollbacks). `POST /api/auth/refresh` rotates refresh tokens atomically (`WHERE refresh_token_hash = ?`), detects reuse and revokes the entire session family, and enforces HMAC session-bound `X-CSRF-Token`.
3. **Revoke & Logout Fixes (F10 + F11):** `POST /api/auth/revoke` and `POST /api/keycloak/revoke` enforce strict ownership/tenant checks (`TokenRevocationStore.revoke_with_ownership`); `POST /api/auth/logout`, `POST /api/auth/logout-all`, and `GET /api/auth/sessions` manage active server sessions cleanly; [`web/app.js`](../../web/app.js) and [`web/ura_shell.js`](../../web/ura_shell.js) call `/api/auth/logout` and `/api/auth/logout-all` and no longer store bearer tokens in `localStorage`.
4. **Verification, Password Reset, Two-Step, Passkeys, OAuth State CSRF & Registration (F12 + F13):**
   - `POST /api/auth/verify-email`, `/verify-email/resend`, `/forgot-password` (anti-enumeration), `/reset-password` (single-use, expiring, revokes all sessions).
   - `POST /api/auth/login` enforces `TwoStepService` challenge (`two_step_challenge` token rejected everywhere else; completed at `/api/auth/two-step/complete`).
   - WebAuthn ES256 P-256 passkey registration/login (`/api/auth/passkey/*`) using OSS `cryptography`, verifying strict `urlparse` hostname origins (`host == rp_id`), `rpIdHash`, UP flag, and monotonic `sign_count` clone defense.
   - Google OAuth `/login` + `/callback` validates HttpOnly single-use `state` (`OAuthStateManager`), requires verified email, sets HttpOnly session cookies, and redirects cleanly without `?token=` in query parameters.
   - Registration collects and persists `country`, `currency`, `timezone`, `industry` on the company record, shows pilot capacity status, and masks unhandled errors behind `correlation_id`.
5. **People, Principal Separation & Account Lifecycle:** `/api/auth/invitations` enforces human-only invitations (`SYSTEM_AGENT` refused); `/api/auth/principals` separates `human_employees` from `ai_employees` and blocks AI principals from interactive sign-in; `/api/auth/account/export` & `/api/auth/account/delete` perform password-confirmed export and governed deactivation/erasure.

### Live vs Sandbox / Unconfigured
- **Live Locally:** Server sessions, cookies, CSRF, rotating refresh reuse protection, F11 revoke isolation, WebAuthn ES256 passkeys, TOTP 2FA gate, human invitations, account export/delete, migration up/down on isolated SQLite, and live desktop (`1280×720`) + phone (`390×844`) `jsdom` browser E2E (`tests/step11_p1_browser_auth.js`).
- **Not Configured / Unverified Here:** Live external transactional SMTP dispatch (`ZONATA_SMTP_HOST` unset -> returns `"NOT_CONFIGURED"` honestly; verification test outbox strictly restricted to `ZONATA_TEST_MODE=1` and disabled in staging/production), live Google OAuth credentials (`GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` unset -> `/login` returns `503 OAUTH_NOT_CONFIGURED`), and live Chromium WebAuthn hardware authenticator click-through.

---

## 3. Commands Run & Test Results

- **Failing-first proof (before Phase 1 patches):** `ZONATA_TEST_MODE=1 ZONATA_DB_DIALECT=sqlite python3 -m pytest tests/test_step11_p1_auth_people.py -v` -> **`7 failed in 7.31s`**.
- **Phase 1 + UI Smoke + Apple UI + Pilot + Company + SaaS Security Regression:**
  - `tests/test_step11_p1_auth_people.py`, `tests/test_ui_shell_smoke.py`, `tests/test_settings_v2_ui_smoke.py`, `tests/test_restricted_pilot_operating_envelope.py`, `tests/test_saas_platform_integration.py`, `tests/test_saas_failure_injection_and_qualification.py`, `tests/test_company_setup.py`, `tests/test_company_deletion_export.py`, `tests/test_apple_app_shell.py`, `tests/test_apple_entry_flows.py`, `tests/test_apple_accessibility_qa.py` -> **`156 passed in 125.22s` (`0 failed`, `0 skipped`)**.
  - Rule 25 & Rule 34 linters -> **`[PASS]`**.
- **Internal Reviewer Re-Audit (`fe45261e`):** **`PASS`** (after remediating 5 Blocker/Major + 4 Minor findings from initial review).
- **Post-commit Phase 1 + Preservation Suite:** recorded after commit below.

---

## 4. Cost, Rollback & Owner Actions

- **Cost:** `$0` (uses Python stdlib, `cryptography`, `jsdom`, and local SQLite/PG16 schemas; zero paid external services).
- **Rollback Steps:**
  1. `git revert <phase1-commit-sha>` on `step11-operational-autonomy`.
  2. Apply `migrations/pg/0038_step11_p1_identity_sessions.down.sql` (or `migrations/common/0038_step11_p1_identity_sessions.down.sql`).
- **Owner Actions Required:**
  1. Configure `ZONATA_SMTP_HOST` / `ZONATA_SMTP_PORT` / `ZONATA_SMTP_FROM` (+ `ZONATA_SMTP_USERNAME`/`PASSWORD`) and a verified sending domain when ready for live email verification & reset delivery.
  2. Configure `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in hosting env when enabling Google Sign-In.
  3. Have OpenCode Supervisor review Phase 1 (`docs/reviews/step11-p1-review.md`) and sign [`fix-010.md`](../../security/fix_requests/fix-010.md) & [`fix-011.md`](../../security/fix_requests/fix-011.md).
