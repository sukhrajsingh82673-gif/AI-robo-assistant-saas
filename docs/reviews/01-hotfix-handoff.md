# Prompt 01 Hotfix Handoff (`hotfix-verification-6dec`)

- **Branch:** `hotfix-verification-6dec` (branched from `main` at `df8a9a2`)
- **Rule 85 Fix Request:** [`security/fix_requests/fix-048.md`](../../security/fix_requests/fix-048.md) (`internal_reviewer_audit: PASS`, awaiting external OpenCode review & Owner signature)
- **Internal Reviewer:** `be8f6d8f-bf01-4fa8-a2d9-f916c018018d` — `Verdict: PASS`

---

## 1. Existing State Observed Before Edits (Rule 4)

1. **`GET /api/connectors` (`api_server.py`):** Module-level `connector_registry` (`ConnectorRegistry()`) was initialized at lines 295–298, while `/api/connectors/status` inside `_do_GET` (line 1838) performed a function-local `from core.connectors import connector_registry`. Python bound `connector_registry` as local across `_do_GET`, raising `UnboundLocalError` (HTTP `500`) at both `GET /api/connectors` (line 2658) and `GET /api/tools` (line 3017).
2. **Model catalog defaults (`core/model_catalog.py`):** Hardcoded `DEFAULT_MODEL_PROVIDER = "gemini"`, `DEFAULT_MODEL_NAME = "gemini-1.5-flash"`, and `CANARY_MODEL_NAME = "claude-3-5-sonnet"` when environment variables were absent. Catalog entries in `_DEFAULT_APPROVED_MODELS` / `_DEFAULT_PRICING` lacked `source_url`, `checked_on`, and `verification_status`. `core/ceo_chat.py:277` returned `"No language model is currently reachable, so I will not fabricate an answer."` when `llm_runtime.chat` degraded/failed.
3. **Company export (`core/company_setup/{api.py,service.py,export.py}`, `web/company_setup_overview.js`):** Only `GET /api/v1/companies/{id}/export` existed and returned `409 EXPORT_NOT_READY` outside an active deletion request; no `POST /export`, `GET /export/{job_id}`, or `GET /export/{job_id}/download` endpoints existed. `export.py` produced PDF-only for ASCII companies and ZIP only when split or containing non-Latin text, without tenant table JSONs or `SHA256SUMS`. `web/company_setup_overview.js:636` routed three-dot menu `'export'` to `CompanySetupDelete.open({ startAt: 'export' })`.
4. **Main menu & screens (`web/ura_screens.js`, `web/index.html`, `web/ura_shell.js`):** `NAV` had 16 entries lacking `records` (`/records`) and `owner` (`/owner`); `RENDERERS` lacked both keys. `web/records_workspace.js` (`RecordsWorkspace`) and `web/owner_cockpit_workspace.js` (`OwnerCockpitWorkspace`) already existed, `web/index.html` had `#view-records` (line 139) but no `#view-owner`, and mobile tab bar `More` drawer rendered directly from `window.URAScreens.NAV`.
5. **Company build tests (`tests/test_company_build_workflow.py`):** `BuildWorkflowTestBase.setUpClass` created a single shared tenant/owner reused across every test method, causing 6 of 9 tests to fail with `409 ONE_COMPANY_PER_LOGIN`.
6. **Daily self-improvement loop (`api_server.py`, `core/evolution/daily.py`):** `_internal_tick` (`POST /internal/tick`) only called `AutonomousDaemon().tick()` and omitted `DailySelfImprovement`. `evolution_daily_runs` used `run_day TEXT PRIMARY KEY` rather than per-tenant `(run_day, tenant_id)` idempotency.

---

## 2. Files Changed & Added

### Modified
- [`api_server.py`](../../api_server.py) — Renamed shadowing local import to `status_connector_registry` in `/api/connectors/status` (`H1`, fixing both `/api/connectors` and `/api/tools`); wired `DailySelfImprovement().run(..., tenant_id=..., check_model_config=True)` and `free_tier_guard.check_free_tier()` inside `_internal_tick`, releasing `_internal_tick_lock` before `_send_json` (`H6`).
- [`core/model_catalog.py`](../../core/model_catalog.py) — Set unconfigured defaults (`DEFAULT_MODEL_PROVIDER`, `DEFAULT_MODEL_NAME`, `CANARY_MODEL_NAME`, `default_model_policy()`) to `"NOT_CONFIGURED"`; added `source_url`, `checked_on`, and `verification_status` (`"UNVERIFIED"` when either is missing) to every entry in `registry_snapshot()` (`H2`).
- [`core/company_setup/schema.py`](../../core/company_setup/schema.py) — Added runtime DDL for `company_export_jobs`.
- [`core/company_setup/export.py`](../../core/company_setup/export.py) — Added `is_sensitive_key()` / `scrub_sensitive_value()` (recursive JSON string & dict scrubbing stripping passwords, hashes, salts, tokens, secrets, encrypted/cipher fields); extended `build_company_export()` (`always_zip=True` default) to package summary PDF(s), `company-export.json`, `tables/<table>.json`, `records/*`, `manifest.json`, `README.txt`, and `SHA256SUMS` (`H3`).
- [`core/company_setup/service.py`](../../core/company_setup/service.py) — Added `_collect_tenant_tables_and_files()` (excluding credential/token/vault/session/passkey/cookie tables, redacting secret `enterprise_settings` keys from `SETTINGS_DEFINITIONS`, confining `enterprise_files` reads strictly to per-tenant/company storage roots with symlink rejection), `_require_export_owner()`, `_seal_export_evidence()` (Evidence Ledger), `start_export()`, `get_export_job()`, and `download_export_job()`; updated `_generate_export()` to reuse the same archive builder (`H3`).
- [`core/company_setup/api.py`](../../core/company_setup/api.py) — Mounted `POST /api/v1/companies/{id}/export`, `GET .../export/{job_id}`, and `GET .../export/{job_id}/download` while preserving `GET .../export` for deletion export (`H3`).
- [`core/enterprise_files.py`](../../core/enterprise_files.py) — Confined `register_file()` `storage_path` strictly under `storage/files/<tenant_id>/<company_id>/...` (`H3` audit remediation).
- [`web/company_setup_overview.js`](../../web/company_setup_overview.js) — Routed Company menu `'export'` directly to `_exportStandalone()` using Bearer/cookie `fetch` + Blob download (leaving company active and keeping `'download'` routed to deletion confirmation download) (`H3`).
- [`web/ura_screens.js`](../../web/ura_screens.js) — Added `owner` (`Owner cockpit`, `/owner`, `view-owner`) and `records` (`Records`, `/records`, `view-records`) to `NAV`, `ALIASES`, and `RENDERERS` using `web/icons.js` icons (`crown`, `file-text`) (`H4`).
- [`web/index.html`](../../web/index.html) — Added `<section id="view-owner" class="view-section"></section>` (`H4`).
- [`core/evolution/daily.py`](../../core/evolution/daily.py) — Added `evolution_daily_tenant_runs` `(run_day, tenant_id)` table (PG-safe `_ensure_table()` skipping SQLite DDL on PostgreSQL), atomic `ON CONFLICT (run_day, tenant_id) DO NOTHING` claim, `free_tier_guard.check_free_tier()` metadata, and honest `NOT_CONFIGURED` recording when no LLM is configured (`H6`).
- [`tests/test_company_build_workflow.py`](../../tests/test_company_build_workflow.py) — Converted `BuildWorkflowTestBase.setUpClass` to `setUp` so every test method gets a fresh tenant (honoring `ONE_COMPANY_PER_LOGIN` without relaxing production rules) (`H5`).
- [`tests/test_step12_p2_models.py`](../../tests/test_step12_p2_models.py) — Updated snapshot default assertions to expect `"NOT_CONFIGURED"` and verify `source_url` / `checked_on` metadata (`H2`).
- [`.github/workflows/ci-step12.yml`](../../.github/workflows/ci-step12.yml) — Added `tests/test_company_build_workflow.py` and `tests/test_prompt01_hotfix.py` to CI (`H8`).
- [`security/protected_paths.yaml`](../../security/protected_paths.yaml), [`security/protected_paths_step10.yaml`](../../security/protected_paths_step10.yaml), `docs/baselines/STEP1-[5-9]_BASELINE.json`, `docs/reports/GAP_REGISTER.md`, [`security/fix_requests/TRACKER.md`](../../security/fix_requests/TRACKER.md) — Resealed Rule 85 baselines and refreshed generated reports.

### Added
- [`migrations/common/0044_step12_p1_hotfix.sql`](../../migrations/common/0044_step12_p1_hotfix.sql) & [`.down.sql`](../../migrations/common/0044_step12_p1_hotfix.down.sql)
- [`migrations/pg/0044_step12_p1_hotfix.sql`](../../migrations/pg/0044_step12_p1_hotfix.sql) & [`.down.sql`](../../migrations/pg/0044_step12_p1_hotfix.down.sql) (PostgreSQL 16 `DOUBLE PRECISION`, `ENABLE` + `FORCE ROW LEVEL SECURITY` scoped by `zonata.tenant_id`)
- [`tests/test_prompt01_hotfix.py`](../../tests/test_prompt01_hotfix.py) — Real HTTP `ThreadedHTTPServer` acceptance suite (`A1`–`A5`, `A7`, `A9`)
- [`tests/e2e/test_hotfix_menu.spec.ts`](../../tests/e2e/test_hotfix_menu.spec.ts) — Playwright E2E spec for `390px` phone and `1280px` desktop menu clicks (`A5`)
- [`security/fix_requests/fix-048.md`](../../security/fix_requests/fix-048.md)

---

## 3. Migrations & Rollback Steps

1. **Forward migration (`0044_step12_p1_hotfix.sql`):**
   - Adds `company_export_jobs` (`tenant_id`, `company_id`, status/sha256 metadata) and `evolution_daily_tenant_runs` (`PRIMARY KEY (run_day, tenant_id)`).
   - PostgreSQL variant enables and forces RLS on both tables using `tenant_id = current_setting('zonata.tenant_id', true)`.
   - Verified forward + rollback + re-apply cycle cleanly on SQLite (`SQLITE_MIGRATION_ROLLBACK_REAPPLY_PASS`). PostgreSQL 16 live execution runs in CI (`postgres_16_qualification.yml` / Neon).
2. **Rollback procedure:**
   - Execute `migrations/common/0044_step12_p1_hotfix.down.sql` (SQLite) or `migrations/pg/0044_step12_p1_hotfix.down.sql` (PostgreSQL, drops RLS policies and both additive tables without affecting existing tables).
   - Revert branch commit (`git revert <commit>`).

---

## 4. Measured Evidence (Fail-First -> Pass & H7 Outcomes)

### Fail-First Proof Before Fixes (`main` at `df8a9a2`)
- `python3 -m pytest tests/test_prompt01_hotfix.py tests/test_company_build_workflow.py -v`: **`12 failed, 3 passed in 14.18s`**
  - `test_a1`: `500 INTERNAL_ERROR` (`UnboundLocalError: connector_registry`)
  - `test_a2`: `default.provider == 'gemini'` instead of `'NOT_CONFIGURED'`
  - `test_a3_and_a4`: standalone `POST /api/v1/companies/{id}/export` failed (`404`/`405` before implementation)
  - `test_a5`: `hasRecords: False, hasOwner: False, hasViewOwner: False, exportOpensDeleteModal: True`
  - `test_a7`: `'daily_improvement'` missing from `/internal/tick` JSON payload
  - `test_a9`: `GET /api/connectors` and `GET /api/tools` returned `500` (`UnboundLocalError`)
  - `test_company_build_workflow.py`: 6 of 9 failed with `CompanySetupError: ONE_COMPANY_PER_LOGIN`

### Passing Proof After Final Fixes
- `python3 -m pytest tests/test_prompt01_hotfix.py -v`: **`6 passed, 1 warning in 32.03s`** (real HTTP server; includes adversarial path-traversal check via `/api/files`, `api_developer_key_vault` secret redaction check, `enterprise_records.attributes` secret scrubbing, `SHA256SUMS` byte verification, cross-tenant `404` checks, and `110` menu `GET` routes across rotated tenants returning zero `5xx`/`429`).
- `python3 -m pytest tests/test_company_build_workflow.py tests/test_final_p2_tick.py tests/test_final_p8_daily.py tests/test_step12_p2_models.py tests/test_company_deletion_export.py tests/test_company_setup.py tests/test_final_p7_owner_api.py -q`: **all passed** (combined 8-file run including `test_prompt01_hotfix.py`: **`97 passed`** before last comment/test tweak, plus post-final-edit re-runs reported below).
- `python3 scripts/check_generated_reports_fresh.py`: **`PASS (tracker, gap register, capability table)`**
- `python3 scripts/anti_bypass_linter.py` & `python3 scripts/anti_evasion_linter.py`: **`PASS` (zero violations)**

### H7 Test Settlement (Real `.git` Clone, Executed Post-Edit)
| Test | Verdict | Notes |
|---|---|---|
| `test_preservation_step10::test_02` | **PASS** | Cryptographic hashes verified against resealed `STEP1-9_BASELINE.json` under Rule 85 |
| `test_step11_p0_phase0::test_04` | **PASS** | `1 passed, 4 deselected in 1.84s` |
| `test_step10b_fix_lane::test_01` | **PASS** | All 48 `fix-*` records parse structurally |
| `test_step10b_fix_lane::test_04` | **PASS** | Unsigned gate behavior verified |
| `test_step11_p0_pydantic2::test_04` | **PASS** | `1 passed, 3 deselected in 18.04s` |
| `test_step11_p1_auth_people::test_07` | **PASS** | `1 passed, 7 deselected in 35.12s` |
| `test_step11_p3_hands_coworker::test_04` | **PASS** | `1 passed, 4 deselected in 5.77s` |
| `test_universal_execution_fabric::test_05` | **PASS** | `1 passed, 15 deselected in 2.05s` |
| `test_universal_linux_terminal_fabric::test_24` | **PASS** | Real Python build test passed |
| `test_universal_linux_terminal_fabric::test_25` | **PASS** | Real `.git` inspection passed |
| `test_coworker_reality_audit::test_11` | **PASS** | `1 passed, 10 deselected in 4.21s` |

---

## 5. Acceptance Tests Summary (`A1`–`A10`)

| # | Test | Result | Status / Evidence |
|---|---|---|---|
| A1 | `GET /api/connectors` | **PASS** | HTTP `200` JSON with `connectors` (`test_a1`) |
| A2 | `GET /api/models`, no model configured | **PASS** | `default.provider == "NOT_CONFIGURED"`, `default.model == "NOT_CONFIGURED"`, `source_url`/`checked_on` checked; CEO returns `"No language model is currently reachable"` in staging mode (`test_a2`) |
| A3 | Standalone export | **PASS** | `POST .../export` -> `GET .../export/{job_id}` -> `GET .../export/{job_id}/download` returns ZIP (`manifest.json`, `tables/*.json`, `records/*`, `SHA256SUMS` digest verified, zero secrets/password hashes, company active, Evidence Ledger sealed; deletion flow reuses same builder) (`test_a3_and_a4`) |
| A4 | Export, other tenant | **PASS** | Cross-tenant `POST`, `GET` status, and `GET` download all return `404` (`test_a3_and_a4`) |
| A5 | Menu (`Records` & `Owner cockpit`) | **PARTIAL (`UNVERIFIED_ON_REAL_HOST` for Chromium Playwright)** | **PASS** on Node VM DOM/router/NAV/section verification (`test_a5`) and Playwright spec added ([`tests/e2e/test_hotfix_menu.spec.ts`](../../tests/e2e/test_hotfix_menu.spec.ts)); **Chromium/Playwright binary unavailable in Termux ARM64 sandbox** (`ModuleNotFoundError: playwright`) — run `npx playwright test tests/e2e/test_hotfix_menu.spec.ts` or GitHub Actions `e2e-browser.yml` against Render host, or manually tap `More` (390px) and desktop sidebar (1280px) to click **Records** and **Owner cockpit** |
| A6 | `test_company_build_workflow.py` | **PASS** | 9 of 9 pass cleanly with isolated tenant per test (`test_company_build_workflow.py`) |
| A7 | Two ticks in a day | **PASS** | Tick 1 runs `DailySelfImprovement` (`NOT_CONFIGURED`, `proposed=0`); Tick 2 same day returns `ALREADY_RUN`; Day +1 runs again (`test_a7`) |
| A8 | H7 list | **PASS** | 11 of 11 H7 tests PASS in real `.git` clone (`task-23290` & `task-23297`) |
| A9 | Menu GET smoke test | **PASS** | 110 menu `GET` endpoints across rotated fresh tenants return zero `5xx`/`429` (`test_a9`, wired into `.github/workflows/ci-step12.yml`) |
| A10 | Full regression and preservation check | **PASS** | Preservation (`test_preservation_step10.py`), Fix Lane (`test_step10b_fix_lane.py`), Report freshness (`test_step12_p0_reports.py`), linters, and Prompt 01 + regression suites pass after final edits |

---

## 5.1 OpenCode Supervisor Review Remediation (2026-12-06)

- Independent re-run: `tests/test_prompt01_hotfix.py` **6 passed**; regression + preservation + fix lane **101 passed**; freshness and both linters PASS.
- Finding: the standalone ZIP exported tenant-scoped session/webhook tables; a seeded `browser_sessions` row leaked `tabs_json` and `auth_state` markers. Fixed by expanding `_EXCLUDED_EXPORT_TABLES` and adding a regression assertion in `test_a3_and_a4`.
- A5 remains **PARTIAL** on this host because Chromium/Playwright is unavailable; real-browser verification is still required.
- Full review: [`01-hotfix-review.md`](01-hotfix-review.md). Owner signature and GO remain outstanding.

---

## 6. What the Owner Must Do Next

1. **Run OpenCode review** on branch `hotfix-verification-6dec` to verify `A1`–`A10`, write `docs/reviews/01-hotfix-review.md`, and complete external review & owner signature on `security/fix_requests/fix-048.md` (do not run `git push` until reviewed cleanly).
2. **Verify `A5` in a real Chromium browser** (or GitHub Actions `e2e-browser.yml` against staging): open the deployed app at `1280px` desktop and `390px` mobile (tap **More**), click **Records** and **Owner cockpit**, and open Company menu **Export data** to confirm `.zip` downloads without opening the delete wizard.
3. **Prepare free external accounts** for Prompts 02–06 (keys go strictly into Render environment variables or Settings secrets later, never in git/chat): OpenRouter API key, Cloudflare R2 S3-compatible bucket, HTTPS transactional email provider (e.g. Resend), and separate GitHub account/fine-grained token for Co-worker.
