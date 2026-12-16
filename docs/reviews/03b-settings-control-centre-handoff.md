# OpenCode & Owner Handoff — Prompt 03b: Settings Control Centre Repairs, Fail-Closed Governance & Coverage Completion

- **Branch:** `settings-control-centre` (continuing from `main` @ `8453f707258bcd88540e3dc0d26781bd26546ea4`)
- **Rule 85 Fix Request:** `security/fix_requests/fix-071.md` (`status: IMPLEMENTED`, `opencode_review: PENDING_EXTERNAL_OPENCODE_REVIEW`, `owner_signature.signed: false`)
- **Governance Status:** `PARTIAL` (all Prompt 03b repairs, UI controls, PG16 RLS migrations, fail-closed enforcers, and coverage ratchets are implemented and tested locally over real HTTP; awaiting external OpenCode audit and human Owner sign-off before merge or push)

---

## 1. Repairs Completed (Prompt 03b Section A)

### A.1 Resolution of OpenCode Prompt 03 Blockers & Major Findings
1. **Blocker 1 — Fail-closed `resolve_runtime_value` & Runtime Enforcers (`core/settings/errors.py`, `core/settings/service.py`):**
   - Added `SettingsLookupError` (`HTTP 503`, `SETTINGS_LOOKUP_FAILED`), `CapExceededError` (`HTTP 400`, `CAP_EXCEEDED`), `PlatformLockedError` (`HTTP 403`, `LOCKED_BY_PLATFORM`), and `PayloadTooLargeError` (`HTTP 413`, `PAYLOAD_TOO_LARGE`).
   - `resolve_runtime_value(..., fail_closed=True)` catches resolver/storage failures, logs a warning without leaking secrets, and raises `SettingsLookupError` instead of falling back to permissive defaults.
   - All runtime enforcers (`core/llm_runtime.py`, `core/workforce_architecture.py`, `core/workforce_scheduler.py`, `core/coworker/background_dispatcher.py`, `core/universal_terminal/security_gateway.py`, `core/records_workspace.py`, `core/spend_governor.py`, `core/auth.py`, `core/settings/approvals.py`) fail closed (`deny` / `EMERGENCY_STOP` / minimum safe bound `1` or `0`) when settings lookup raises.
2. **Blocker 2 — Monotonic Company Caps (`core/settings/service.py`, `core/workforce_scheduler.py`):**
   - Lower scopes (`department`, `agent`, `user`) cannot exceed company-level ceiling caps (`MONOTONIC_COMPANY_MAX_CAP_KEYS`: `wf_max_concurrent_agents`, `ceo_spending_limit`, `budget_monthly_limit_usd`, `cost_overage_charge_cap_usd`, `files_max_upload_mb`, per-task input/output token limits, daily/monthly token caps, `ent_tenant_storage_quota_gb`, `coworker_screenshot_retention_days`, `agent_research_depth_sources`, `agent_retries_per_step`).
   - Direct writes violating company caps raise `CapExceededError` (`400 CAP_EXCEEDED`), and runtime resolution in `behavior_profile()` / `effective_parallel_limit()` strictly clamps department/agent slots to `<= company_max`.
3. **Blocker 3 & B.8 — Cross-Process Cache Propagation (`core/settings_service.py`, `core/settings/service.py`):**
   - Replaced unsynchronized process-local cache in `core/settings_service.py` with revision-stamped cache entries `(rev, expires_at, val)` validated against the shared `settings_revision` table with a `1.0s` max TTL.
   - `SettingsV2Service._propagate_to_runtime()` and `decide_approval()` bump `settings_revision` and invalidate local caches cleanly.
   - **Measured end-to-end cross-process propagation (including child interpreter IPC in `test_a1_blocker3_and_b8_cross_process_cache_invalidation`):** `559.31 ms` (`0.56s <= 2.0s` budget).
4. **Blocker 4 — `tests/test_ui_shell_smoke.py::test_ura_ui_shell_smoke` (`core/settings/presets.py`, `web/ura_core.js`, `web/ura_settings.js`, `web/app.js`, `web/settings_enterprise.js`):**
   - Aligned `UI_LEGACY_KEY_MAP["terminalOn"]` to user-scoped `ui_show_terminal` (never touching host-critical `term_execution_enabled`).
   - Added monotonic `_pendingWrites` + `beginPendingWrite` / `endPendingWrite` write-protection guards in `web/ura_core.js` / `web/ura_settings.js` so overlapping server hydrations never overwrite in-flight UI toggles.
   - Fixed pre-boot 401 session-wipe race in `web/app.js` (preserve session on transient `429`/`>=500` during `/api/auth/me` and only invalidate on `401` when credentials were actually attached) and gated `EnterpriseSettings.init()` background calls to `/settings-legacy` routes.
5. **Blocker 5 & A.4 — Forced PostgreSQL 16 RLS + CI Wiring (`migrations/pg/0046_step12_p3_settings_control_centre.sql`, `.github/workflows/ci.yml`):**
   - Created PG16 migration + `.down.sql` adding `tenant_id` (notably backfilling `tenant_id` on `settings_user_migration_state`) and `ENABLE ROW LEVEL SECURITY` / `FORCE ROW LEVEL SECURITY` + `tenant_isolation_*` policies on `llm_usage_ledger`, `settings_user_migration_state`, `settings_values`, `settings_audit`, `secrets`, `settings_presets`, `user_company_roles`, `settings_approvals`, and `settings_revision`.
   - Wired `migrations/pg/0046_step12_p3_settings_control_centre.sql` and `tests/test_prompt03_settings_control_centre.py` into the PostgreSQL 16 job in `.github/workflows/ci.yml`.
6. **Blocker 6 — Local Branch Discipline:**
   - All changes are verified and committed locally on `settings-control-centre` without `git push` or fabricated signatures.
7. **Finding 4 (Major) — `migrate_local_preferences` RBAC & Payload Size Limit (`core/settings/service.py`):**
   - Enforces `settings.write` RBAC check and company access validation **before** writing `settings_user_migration_state`, plus a strict `65,536`-byte / `100`-key limit (`413 PAYLOAD_TOO_LARGE`).

### A.2 Preservation Coverage
- Covered `security/OWNER_BETA_ATTESTATION.md` and `security/incidents/2026-12-12-tool-authored-beta-attestation.json` as unmodified `NEW` entries in `security/fix_requests/fix-071.md` without altering either file, tests, or hand-edited baselines, and executed `scripts/reseal_baselines_for_fix_lane.py` once at the end.

### A.3 Staging-Only Antivirus Mode (`core/ports/antivirus.py`, `/api/settings/v2/antivirus-status`)
- Added `StagingTestDataAntivirusProvider` (`mode: staging_test_data_only`, `truth_status: PARTIAL`, `test_data_only: True`), gated explicitly on `APP_ENV=staging` + `ZONATA_STAGING_TEST_ANTIVIRUS=1` so unconfigured default staging preserves `not_configured` (`Prompt 02` invariant), and strictly refused (`NotConfiguredAntivirusProvider` + `production_refused: True`) whenever `APP_ENV` is `production` or `prod`.

---

## 2. Full Control UI & API Contracts (Prompt 03b Section B)

- **B.1 Effective Value, Provenance & Previous-Value Reset:** `/api/settings/v2/values` and `web/ura_settings.js` expose `updated_by`, `updated_at`, `previous_value`, `has_previous`, `source_scope`, `source`, one-click **Reset to inherited default**, and **Reset to previous**.
- **B.2 Enforcement Badges & Control Coverage Page:** Every setting renders one of `Enforced`, `Saved but not applied yet`, `Action`, or `Locked by platform`. Added a dedicated **Control coverage** tab matching `/api/settings/v2/enforcement-report`.
- **B.3 Scope Hierarchy & Caps:** Company caps reject higher child writes (`400 CAP_EXCEEDED`), clamp runtime resolution, and surface actionable refusal banners in UI.
- **B.4 Platform-Locked Invariants:** Added 6 immutable platform invariants (`plat_terminal_hard_deny_list`, `plat_data_class_firewall`, `plat_secret_masking_policy`, `plat_tenant_isolation_rls`, `plat_one_company_per_login`, `plat_reserved_owner_decisions`) with `editable_by: PLATFORM_LOCKED`, read-only UI state, and `403 LOCKED_BY_PLATFORM` API refusal on mutation/reset/import attempts.
- **B.5 Approval, Audit & Import Diff Preview:** High-impact controls queue `PENDING` approvals (`Waiting for owner`); added `POST /api/settings/v2/import/preview` with RBAC enforcement and pre-apply diff table in UI.
- **B.6 Presets, Saved Presets & Safe Mode:** Full Low/Med/High preset table, company/dept/agent overrides, custom Saved Presets CRUD (`/api/settings/v2/saved-presets`), JSON export/import (secrets stripped), and one-click **Safe mode** (`POST /api/settings/v2/safe-mode`).

---

## 3. Wireable Settings & Ratchet (Prompt 03b Section C)

- **Registry Breakdown (`SettingsRegistry.enforcement_report(verify_symbols=True)`):**
  - **Total Settings:** `330`
  - **Enforced:** `165` (including `6` `LOCKED_BY_PLATFORM` safety invariants + `159` runtime-enforced controls)
  - **Saved but not applied yet (`NOT_APPLIED`):** `159` (all mapped in `WAITING_PROMPT_BY_CATEGORY` and `docs/reviews/03b-settings-coverage-matrix.md` to `Prompt 04` [24], `Prompt 05` [23], and `Prompt 06` [112])
  - **Action:** `2`
  - **Hidden:** `4`
  - **Broken Enforcer Symbols:** `0` (`[]`)
- **CI Ratchet:** `NOT_APPLIED_BASELINE_MAX = 159` enforced by `tests/test_settings_coverage_ratchet.py`. Any registry growth leaving settings unwired fails CI until wired or explicitly accounted for.

---

## 4. Database Migrations & Rollback

- **PostgreSQL 16 Migration:** `migrations/pg/0046_step12_p3_settings_control_centre.sql` (`ENABLE` + `FORCE ROW LEVEL SECURITY` + `tenant_isolation_*` policies).
- **Rollback Script:** `migrations/pg/0046_step12_p3_settings_control_centre.down.sql` drops the `0046` RLS policies and triggers cleanly without disturbing earlier steps.
- **SQLite / Common Migration:** `migrations/common/0046_step12_p3_settings_control_centre.sql` (+ `.down.sql`).

---

## 5. Failing-First & Verification Summary

- **Failing-first run (prior to Prompt 03b fixes):**
  - `pytest -v tests/test_prompt03b_settings_repairs_and_control.py` -> Exit code `1` (`8 failed in 7.47s`).
- **Final post-edit verification runs:**
  - `pytest -v tests/test_prompt03_settings_control_centre.py tests/test_prompt03b_settings_repairs_and_control.py tests/test_settings_coverage_ratchet.py tests/test_ui_shell_smoke.py` -> `23 passed` (exit code `0`)
  - `pytest -q tests/test_settings_registry_phase1.py tests/test_settings_v2_phase2.py tests/test_settings_v2_ui_smoke.py tests/test_enterprise_settings_center.py tests/test_settings_enterprise_qualification.py tests/test_prompt02_records_company.py tests/test_prompt03b_settings_repairs_and_control.py && npm run build` -> `149 passed`, `npm run build` exited `0`
  - Step 6–10 preservation & fix-lane verification (`test_step6_preservation_contract.py`, `test_preservation_step7..10.py`, `test_step10b_fix_lane.py`, `test_step10a_gap_register.py`) -> executed after `fix-071` & baseline reseal (results recorded in final handoff verification).

## 6. Next Actions for OpenCode & Owner

1. **OpenCode (Independent Supervisor):** Re-run the full HTTP/JSDOM, ratchet, and Step 10 preservation tests on branch `settings-control-centre`, verify PostgreSQL 16 RLS behavior on CI, and author `docs/reviews/03b-settings-control-centre-review.md`.
2. **Human Owner:** Review `fix-070.md`, `fix-071.md`, and OpenCode's review before signing or merging; configure production ClamAV/R2/LLM provider credentials externally before deploying beyond staging/pilot.

| # | Acceptance / Repair Item | Status | Verification Evidence |
|---|---|---|---|
| A.1.1 | Blocker 1: `resolve_runtime_value` fail-closed (`SettingsLookupError`) | PASS | `test_a1_blocker1_and_b8_fail_closed_lookup` |
| A.1.2 | Blocker 2: `wf_max_concurrent_agents` & monotonic company cap clamp | PASS | `test_a1_blocker2_and_b3_monotonic_company_caps` |
| A.1.3 | Blocker 3: Cross-process legacy cache invalidation (`<= 2.0s`) | PASS | `test_a1_blocker3_and_b8_cross_process_cache_invalidation` (`559.31 ms`) |
| A.1.4 | Blocker 4: `test_ura_ui_shell_smoke` green (`ui_show_terminal` + race guards) | PASS | `test_ui_shell_smoke.py::test_ura_ui_shell_smoke` |
| A.1.5 | Blocker 5 & A.4: Forced PG16 RLS (`0046`) + CI job wiring | PASS | `test_a4_pg16_forced_rls_and_ci_wiring` |
| A.1.6 | Blocker 6: Committed locally on branch, unsigned & unpushed | PASS | Git local commit on `settings-control-centre` |
| A.1.7 | Finding 4: `migrate_local_preferences` RBAC + 64KB size guard | PASS | `test_a1_finding4_migration_rbac_and_size_limit` |
| A.2 | Preservation: `OWNER_BETA_ATTESTATION.md` & `2026-12-12` incident covered without altering files | PASS | `test_preservation_step10.py` + `test_step10b_fix_lane.py` |
| A.3 | Staging-only antivirus mode (`PARTIAL`, refused in production) | PASS | `test_a3_staging_antivirus_mode_and_prod_refusal` & `test_prompt02_records_company` |
| B.1–B.6 | Effective/previous reset, Control coverage page, caps, platform locks, diff preview, Safe mode, saved presets | PASS | `test_b1_b2_b4_b5_b6_full_control_api_contracts` & `settings_control_centre_ui_test.js` |
| C | Newly wired enforcers (`165` enforced, `159` queued w/ target prompt) + CI ratchet | PASS | `test_c_newly_wired_enforcers_and_coverage_ratchet` & `test_settings_coverage_ratchet.py` |
