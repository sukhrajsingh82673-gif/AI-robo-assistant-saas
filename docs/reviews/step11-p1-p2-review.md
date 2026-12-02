# Step 11 — Phase 1 & Phase 2 Supervision Review

- **Reviewer:** OpenCode SUPERVISOR (independent of builder)
- **Reviewed SHAs:** Phase 1 `252e239`, Phase 2 `872b8e2` (branch `step11-operational-autonomy`)
- **Review base:** `872b8e2` in isolated worktree (`$HOME/.cache/zonata/wt_step11_p2`)
- **Verdict:** **NOT_READY_TO_MERGE**

## 1. Summary

Phase 1 (identity authority, server sessions, CSRF, revoke/logout, reset/verify,
passkeys, OAuth state) and Phase 2 (unified model gateway, Pollinations egress
guard, live Agent Factory ports, startup fake-port gate) are **functionally
strong and the target security fixes are present and correct on code
inspection**. However the phase suites have **no CI gate**, the browser E2E is
**non-hermetic**, and the branch still carries the unresolved P0 blockers
(DEF11-001/002/003). These block merge.

## 2. Gates Run (on clean `872b8e2`)

| Gate | Command | Observed |
|---|---|---|
| Preservation (Step 10) | `pytest tests/test_preservation_step10.py` | **5 passed** |
| Fix lane (structural) | `validate_fix_lane('.', strict_signatures=False)` | **PASS**, 13 fixes, 13 structurally valid |
| P0+P1+P2 targeted | `pytest test_step11_p0_phase0 test_step11_p1_auth_people test_step11_p2_brain_factory` | **1 failed, 22 passed** (failure = jsdom E2E, see DEF11-008) |
| Baseline determinism | regen `STEP1-9_BASELINE.json` vs disk | **DIFFERS** (35 lines; DEF11-003 still open) |

`fix-010`..`fix-013` are structurally valid and chained hashes verify, so the
fix-lane reseal model holds for the P1/P2 protected files.

## 3. Requirement Verification

### Phase 1

| Req | Claim | Verdict | Evidence |
|---|---|---|---|
| F10 logout revokes server session | web calls logout, no bearer in localStorage | **VERIFIED** | `web/app.js:382-383` calls `/api/auth/logout`; `api_server.py:5178-5204` revokes token + session; legacy `localStorage` token read once then removed (`web/app.js:291-299`). |
| F11 revoke ownership/tenant | strict ownership check | **VERIFIED** | `/api/auth/revoke` → `revoke_with_ownership` (`api_server.py:5162-5176`); cross-tenant 403 and own-token/OWNER/GLOBAL_ADMIN gate (`core/auth.py:305-313`). |
| F12 verify/reset/passkeys/OAuth | routes + single-use + revoke-all | **VERIFIED (routes/logic)** | `/verify-email`, `/verify-email/resend`, `/forgot-password`, `/reset-password` present (`api_server.py:4979-5045`); WebAuthn ES256/rpIdHash/UP/sign_count per handoff. Live SMTP/OAuth correctly reported `NOT_CONFIGURED`. |
| F13 no hardcoded locale / no str(e) leak in registration | request-driven fields | **PARTIAL** | Registration reads `country/currency/timezone/industry` from request with defaults (`api_server.py:4839-4842`); industry hardcode gone; `MAX_DESIGN_PARTNER_ORGS` env-configurable (`api_server.py:1166,1194,4848`). Residual raw `str(e)` leaks remain in other endpoints (DEF11-009). |
| Cookies/CSRF | HttpOnly + CSRF double-submit | **VERIFIED** | HttpOnly access/refresh, SameSite=Lax, `Secure` when https (`api_server.py:669-671`); HMAC-bound CSRF verify on cookie mutations (`api_server.py:726-729`, `core/auth.py:909-920`). |

### Phase 2

| Req | Claim | Verdict | Evidence |
|---|---|---|---|
| F8 Pollinations egress blocked | blocked in staging/prod | **VERIFIED** | `is_strict_env` blocks external egress (`core/llm_runtime.py:338,365-369`; `core/ports/llm.py:975`). Dev still uses Pollinations (acceptable; production is strict). |
| F4 live Agent Factory ports | real adapters + startup gate | **VERIFIED** | Fakes only when `allow_fake_override and not _is_strict_runtime_env()` (`agent_factory/api/routes.py:92-99`); real `Zonata*Adapter` otherwise; `assert_no_fake_agent_factory_ports` wired into startup (`api_server.py:11162-11163`). |

## 4. Defects

### New in P1/P2 review

- **DEF11-007 (Major) — P1/P2 suites absent from CI.** `.github/workflows/ci-step11.yml:89-102`
  runs only P0 + preservation + fabric tests. Neither `tests/test_step11_p1_auth_people.py`
  nor `tests/test_step11_p2_brain_factory.py` is executed. The security-critical
  P1 auth work and P2 gateway/Agent-Factory work therefore have **no CI gate**.
- **DEF11-008 (Major) — Browser E2E non-hermetic.** `tests/test_step11_p1_auth_people.py:560-574`
  unconditionally runs `node tests/step11_p1_browser_auth.js` and asserts exit 0,
  with no skip when `node`/`jsdom` is missing. `jsdom` is declared
  (`package.json:20`) but there is no `npm ci` step in CI or documented local
  install; on a clean checkout the test hard-fails. The handoff's "156 passed"
  (P1) is therefore not reproducible from a clean tree.
- **DEF11-009 (Minor) — residual raw exception leaks.** Multiple HTTP error
  responses return `str(e)` (e.g. `api_server.py:1237,1754,1756,1904,3921`),
  inconsistent with F13's sanitization intent (information disclosure).

### Carried over from P0 (still open on `872b8e2`)

- **DEF11-001 (Blocker) — branch divergence / DEF-016 FK flake.** Branch forked
  from `main@1e07817`, before the Step 10 fix round (`fixes/review-round-1@683435e`),
  so it lacks DEF-013/DEF-016/ONCALL_ROTA/OSS-register fixes; `chunk_24`
  ordering repro and missing `docs/operations/ONCALL_ROTA.md` persist.
- **DEF11-002 (Blocker) — fix-008/009 id collision** with the Step 10 fix round
  (Step 11: Pydantic dual-compat / THIRD_PARTY_LICENSES; Step 10: DEF-016 FK seed /
  DEF-014 OSS). Merge-time ambiguity.
- **DEF11-003 (Major) — baseline determinism regression.** `core/readiness/preservation.py:150`
  calls `is_step10_allowed_path(norm, policy)` without `repo_root`; regeneration
  now differs by 35 lines (was 15). DEF-013 `sort_keys=True` fix exists only on
  the Step 10 branch.
- **DEF11-004 (Minor) — CI actions unpinned; deploy drift.** `ci-step11.yml` uses
  unpinned `actions/checkout@v4` / `setup-python@v5`; `check_deploy_drift.py`
  exits 1 while `render.yaml` targets `ui-redesign`.
- **DEF11-005 / DEF11-006 (Observations)** — Pydantic-2 runtime path not executed
  end-to-end; uncommitted P3 WIP in the shared tree without fix requests.

## 5. Merge Conditions

1. Rebase/merge the Step 10 fix round (`683435e`) so DEF11-001/002/003 close.
2. Wire P1+P2 suites (with `npm ci`) into `ci-step11.yml`; make the E2E skip
   cleanly when `jsdom`/`node` is unavailable (DEF11-007/008).
3. Sanitize remaining `str(e)` error responses (DEF11-009).
4. Resolve DEF11-004 pinning; deploy-drift remains owner-gated.

## 6. Not Exercised Here (environment)

Real PG16 / Temporal / OpenBao / Keycloak / Chromium-WebAuthn and live SMTP /
Google OAuth are unavailable locally; Pydantic-2 runtime path not executed.
These remain CI/owner-gated and are not counted as defects.
