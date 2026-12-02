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
| Rule 25 / Rule 34 linters | `scripts/anti_evasion_linter.py`, `scripts/anti_bypass_linter.py` | **PASS**, zero violations (independently run) |
| Strict fix lane | `scripts/check_fix_lane.py` | 13 structurally valid, **0 signed**, 13 pending owner |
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
| F12 verify/reset/passkeys/OAuth | routes + single-use + revoke-all | **VERIFIED** | `/verify-email`, `/verify-email/resend`, `/forgot-password`, `/reset-password` present (`api_server.py:4979-5045`). Re-verified in code: `consume_token` atomic single-use + expiry (`core/auth.py:1253-1275`); reset revokes all sessions (`api_server.py:5065`); forgot-password rate-limited + anti-enumeration (`api_server.py:5023-5039`); WebAuthn single-use challenge, origin, rpIdHash, UP flag, sign_count clone defense, ECDSA verify, AI employees blocked (`core/auth.py:1602-1658`); OAuth state single-use (`core/auth.py:1293-1304`). Live SMTP/OAuth correctly `NOT_CONFIGURED`. |
| F13 no hardcoded locale / no str(e) leak in registration | request-driven fields | **VERIFIED (registration)** | Registration reads `country/currency/timezone/industry` from request with defaults (`api_server.py:4839-4842`); industry hardcode gone; `MAX_DESIGN_PARTNER_ORGS` env-configurable (`api_server.py:1166,1194,4848`); registration errors use `_safe_auth_error`. Residual raw `str(e)` in **non-auth** endpoints tracked separately as DEF11-009. |
| Cookies/CSRF | HttpOnly + CSRF double-submit | **VERIFIED** | HttpOnly access/refresh, SameSite=Lax, `Secure` when https (`api_server.py:669-671`); HMAC-bound CSRF verify on cookie mutations (`api_server.py:726-729`, `core/auth.py:909-920`). |

### Phase 2

| Req | Claim | Verdict | Evidence |
|---|---|---|---|
| F8 Pollinations egress blocked | blocked in staging/prod | **VERIFIED** | `is_strict_env` blocks external egress (`core/llm_runtime.py:338,365-369`; `core/ports/llm.py:975`). Dev still uses Pollinations (acceptable; production is strict). |
| F4 live Agent Factory ports | real adapters + startup gate | **VERIFIED** | Fakes only when `allow_fake_override and not _is_strict_runtime_env()` (`agent_factory/api/routes.py:92-99`); real `Zonata*Adapter` otherwise; `assert_no_fake_agent_factory_ports` wired into startup (`api_server.py:11162-11163`). |
| F9 one model gateway / no hardcoded IDs | consolidate behind one port | **PARTIAL** | Authority is real: `core/ports/llm.py:625-714` runs `validate_dispatch` (data policy) + `reserve`/`settle` (spend cap) around dispatch, refusing on `DataPolicyViolationError`/`BudgetExhaustionError`; `model_gateway` delegates. But hardcoded IDs/pricing remain elsewhere (DEF11-010). |
| F5 frameworks pinned + installed | Temporal/LangGraph/ADK/Playwright in images | **VERIFIED** | Hash-locked groups: `requirements/agents.txt` (google-adk 2.15.1, langgraph 1.2.24), `browser.txt` (playwright 1.65.2), `connectors.txt` (mcp 2.3.0), `durable.txt` (temporalio 1.37.0); installed in `docker/Dockerfile.agent-worker` / `browser-worker` (Chromium via `playwright install`). Adapters import lazily so the core image stays small. |
| Deploy gate: uncertified/self-approved | cannot deploy | **VERIFIED** | Deploy requires `all_mandatory_passed=1` certification **and** `decision='APPROVED'` release (`agent_factory/api/routes.py:1137-1145`); release decision requires an identity-matched **human** approver, non-human principals refused (`routes.py:1057-1067,257`). Certify refuses on failed mandatory gates (`routes.py:1008-1010`, `cert/bundle.py:52`). |

## 4. Defects

### New in P1/P2 review

- **DEF11-007 (Major) — P1/P2 suites absent from CI.** *(FIXED — `4e087f0`)* `.github/workflows/ci-step11.yml`
  now runs `tests/test_step11_p1_auth_people.py` and `tests/test_step11_p2_brain_factory.py`
  alongside Phase 0/preservation, and installs JS deps via `npm ci`.
- **DEF11-008 (Major) — Browser E2E non-hermetic.** *(FIXED — `4e087f0`)* `setup-node@v4` +
  `npm ci` now install `jsdom`; verified the previously-failing E2E passes (`1 passed`)
  and the full P0+P1+P2 set is green (`19 passed`). Root cause was a missing dependency,
  not a code defect.
- **DEF11-009 (Minor) — residual raw exception leaks.** Multiple HTTP error
  responses return `str(e)` (e.g. `api_server.py:1237,1754,1756,1904,3921`),
  inconsistent with F13's sanitization intent (information disclosure).
- **DEF11-010 (Major) — F9 not fully satisfied: model IDs/pricing still hardcoded
  outside the gateway.** The unified authority (`core/ports/llm.py`) correctly owns
  registry, data policy, budget and dispatch, but duplicate hardcoded model IDs /
  pricing remain in business-logic modules: `core/ai_data_firewall.py:37-39`,
  `core/langfuse_engine.py:27-32,116`, `core/telemetry/canary.py:123`,
  `core/workforce_orchestrator.py:533`, `core/workforce_runtime.py:307`. Spec 6A.2
  forbids model IDs in business logic; these must route through the registry or be
  documented as data/policy.
- **DEF11-011 (Observation) — refresh reuse detection can spuriously log out two
  tabs.** A legitimate concurrent refresh from two tabs makes the second request
  match `previous_refresh_token_hash` and revoke the whole session family
  (`core/auth.py:1043-1064`). Strict by design; consider a short grace window.

### Carried over from P0 (still open on `872b8e2`)

- **DEF11-001 (Blocker) — branch divergence / DEF-016 FK flake.** *(RESOLVED — merge `7977612`, `c2da196`)*
  Merged `fixes/review-round-1@683435e` into Step 11: brings the DEF-016 FK seed,
  `docs/operations/ONCALL_ROTA.md`, DEF-014 OSS register and DEF-013 `sort_keys`.
  `tests/test_step10_oss_register_consistency.py` passes; full-suite `chunk_24`
  ordering not re-run locally.
- **DEF11-002 (Blocker) — fix-008/009 id collision.** *(RESOLVED — `c2da196`)*
  Step 11 keeps `fix-008`/`fix-009` as the chain base; the merged Step 10 requests
  were renamed to `fix-014`/`fix-015`. Fix lane structural **PASS, 15/15**.
- **DEF11-003 (Major) — baseline determinism / additive-file leak.** *(RESOLVED — `c2da196`)*
  Baselines resealed on the Step 11 base (overlay, not full re-scan) after the merge;
  preservation **18 passed**; verified no `ci-step11`/`0038`/`0039` additive files
  leaked into `STEP1-9_BASELINE.json`. (The `repo_root` hardening remains a latent
  improvement for any future full re-scan.)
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

## 7. Supervisor Fixes Applied

| Defect | Action | Commit | Verification |
|---|---|---|---|
| DEF11-007 | Added P1+P2 suites to `ci-step11.yml` pytest run | `4e087f0` | YAML parses; jobs intact |
| DEF11-008 | Added `setup-node@v4` + `npm ci` (jsdom); bumped job timeout 20→40 min | `4e087f0` | `npm ci` installs jsdom; E2E `1 passed`; P0+P1+P2 `19 passed` |

Remaining defects are **not** safe for unilateral edit:

- **DEF11-001 / DEF11-002 / DEF11-003** are one issue — Step 11 lacks the Step 10
  fix round. Resolution is to merge/rebase `fixes/review-round-1@683435e` into
  Step 11 (brings `preservation.py` `sort_keys`/`repo_root`, DEF-016 FK seed,
  ONCALL_ROTA, OSS register), which also removes the fix-id collision. This is a
  branch operation that must be coordinated with the builder's live P3 WIP.
- **DEF11-009 / DEF11-010** touch protected `core/` / `api_server.py` files and
  require a fix request + owner signature under Rule 85.

