# OpenCode & Owner Handoff — Prompt 03: Settings Control Centre

- **Branch:** `settings-control-centre` (from `main` at `8453f707258bcd88540e3dc0d26781bd26546ea4`)
- **Rule 85 Fix Request:** `security/fix_requests/fix-070.md` (`status: IMPLEMENTED`, `opencode_review: PENDING_EXTERNAL_OPENCODE_REVIEW`, `owner_signature.signed: false`)
- **Governance Status:** `PARTIAL` (awaiting external OpenCode review & human Owner sign-off; structural Rule 85 check passes, strict signature check fails closed as required; not pushed to remote)

---

## 1. Existing State Verified Before Writing ("Read Before You Write")
- `web/ura_settings.js`: Previously stored only 31 UI settings in browser `localStorage` (`ura.ui.settings.v1`) via `readSettings`/`saveSettings` in `web/ura_core.js`; server runtime behavior could not observe UI settings.
- `core/settings/definitions.py` & `core/settings/sections.py`: Defined 214 settings across 46 categories and 16 top-level sections, with `/api/settings/v2/*` in `core/settings/api_v2.py` and legacy `/api/settings` in `core/settings_service.py`. Two categories lacked explicit definitions/mappings (`reports` and `coworker`), and `DOMAIN_ALIASES["coworker"]` previously aliased `"coworker"` to `"desktop"`.
- `web/app.js` & `web/ura_screens.js`: `EnterpriseSettings` at `web/settings_enterprise.js` (~2,600 lines) and `web/settings_v2.js` were mounted under `/settings-legacy` while `/settings/*` routes entered `web/app.js`'s closure `handleRoute` during `hashchange` or `window.navigateTo`.

---

## 2. Implemented Capabilities (S1–S4)

### S1 — Server Single Source of Truth (`/api/settings/v2`)
- **Server Persistence & One-Time Migration (`web/ura_core.js`, `core/settings/service.py`, `core/settings/api_v2.py`):**
  - Replaced `localStorage` authority with tenant/company/user persistence via `/api/settings/v2/values`, `/api/settings/v2/bulk`, and `/api/settings/v2/migration`.
  - Browser migrates legacy `ura.ui.settings.v1` values once into `settings_user_migration_state`, marks migration complete, and ignores stale `localStorage` overrides on subsequent browser sessions/reloads (`C1`, `C2`).
- **RBAC, Approvals & Audit (`core/settings/service.py`, `core/settings/definitions.py`):**
  - Unauthorized roles attempting protected changes are denied (`403`), and protected keys marked `requires_approval` (including `ceo_autonomy_level`) queue a `PENDING` approval request (`Waiting for owner`) rather than applying immediately (`C9`).
  - Added `resolve_runtime_secret` and masked write-only credential APIs (`/api/settings/v2/secrets`) returning only `is_set` and `last4` (`C8`).
- **Scope Resolution Fix (`core/settings/resolver.py`):**
  - Fixed `_is_here` and `_context_specific_scope` to constrain candidate scopes by `definition.allowed_scopes` so user-hydrated contexts still report company-scoped overrides (`wf_max_concurrent_agents`) accurately (`overridden_here=True`).

### S2 — 16-Section Settings Control Centre UI (`web/ura_settings.js`, `web/ura_ui.css`, `web/ura_screens.js`, `web/app.js`)
- Rendered all **16 sections** (`core/settings/sections.py`), **48 categories**, and **323 settings** in the Apple-clarity token system (`web/ura_ui.css`, `web/icons.js`, desktop & mobile 360px–1920px, dark mode, logical CSS RTL properties for Arabic).
- Displays setting description, new-user suggested value, current value, default, scope, edit permission role, approval indicator, **Reset**, **History**, global search, `"Changed from default"` and `"Needs attention"` filters, JSON export/import (excluding secrets), and enforcement badges (`Enforced` vs `Saved, not applied yet`).
- `/settings-legacy` remains intact and routed cleanly until Prompt 07.
- Mapped `"coworker": "coworker"` in `DOMAIN_ALIASES`, added user-scoped `ui_show_terminal` in `definitions.py`/`registry.py` so hiding Terminal stays per-user rather than mutating the host-critical `term_execution_enabled` killswitch, and fixed `window.navigateTo` in `web/app.js` to dispatch through `window.handleRoute`.

### S3 — Extended Control Catalog & Presets (`core/settings/definitions.py`, `core/settings/presets.py`)
- **AI Providers & Models:** Enable/disable, secret ref, base URL, timeout, retries for OpenRouter, Google Gemini, OpenAI-compatible, Anthropic, and local Ollama; per-task-class default model + fallback chain for all 8 task classes (`planning`, `reasoning`, `coding`, `summarising`, `extraction`, `vision`, `embeddings`, `chat`); `free_only` vs `paid_allowed`; `TEST` vs `REAL` data class; Rule 10 `source_url` & `checked_on` metadata in `PROVIDER_CATALOG_METADATA`; live 1-token `"Test connection"` endpoint (`POST /api/llm/test`) surfacing result, latency, and rate-limit quota headers.
- **Tokens & Cost:** Per-task-class `max_input_tokens` and `max_output_tokens`; per-agent, per-department, and per-company daily token caps; monthly token & currency caps; cap exhaustion policy (`stop`, `switch_cheaper`, `ask_owner`) and 50/80/100% alert thresholds tracked in `llm_usage_ledger`.
- **Agent Behaviour Presets (`Low` / `Medium` / `High`):** Concrete preset table (`PRESET_TABLE_ROWS` in `core/settings/presets.py`) covering `wf_max_concurrent_agents` (2 / 5 / 10), `agent_self_check_rounds` (0 / 1 / 2), `agent_research_depth_sources` (3 / 8 / 15), `agent_retries_per_step` (1 / 2 / 3), speed vs quality, creativity, answer length, tool breadth, and autonomy ceiling, with per-company/department/agent overrides.
- **Enable/Disable, Co-worker, Storage, Training & Memory:** Toggle & allow/deny controls for agent types, employees, departments, tools, skills, integrations, coworker capabilities (`browser`, `desktop`, `terminal`, `github`), node targeting, working hours, screenshot retention, `human_takeover` triggers, terminal allow/deny lists, S3/R2 storage & upload size/retention/antivirus (turning off antivirus requires a written audit reason), and training/memory retention.

### S4 — Enforcement Registry & Live Runtime Enforcers
- Added `ENFORCED_BY` (`112` verified symbols), `enforcement_report()`, and `verify_enforcer_symbol` in `core/settings/registry.py` + `models.py` + `/api/settings/v2/enforcement-report`. Unwired settings carry `enforcement_status = "NOT_APPLIED"` (`205` items), plus `4` `HIDDEN` and `2` `ACTION` items (`323` total).
- Wired runtime enforcers:
  - `core/llm_runtime.py`: vault secret lookup, per-task model/fallback/token limits, `free_only` & `DATA_CLASS` checks, `check_token_caps`, `record_usage_ledger`, Anthropic adapter, quota header capture, and `api_server.py` routes (`/api/llm/test`, `/api/llm/chat`, `/api/llm/usage`).
  - `core/workforce_architecture.py` & `core/workforce_api.py`: `WorkforceDisabledError` (`SETTING_DISABLED` HTTP 403) in `provision_agent`.
  - `core/workforce_scheduler.py` & `api_server.py`: `behavior_profile`, `effective_parallel_limit`, `dispatch_batch` (`POST /api/workforces/dispatch-batch`) measuring real concurrent slots against `Low` vs `High`.
  - `core/coworker/background_dispatcher.py` & `core/universal_terminal/security_gateway.py`: `CoworkerSettingDisabledError` (`SETTING_DISABLED` HTTP 403) enforcing `coworker_enabled`, capability toggles, UTC `coworker_working_hours`, `human_takeover` triggers, and terminal allow/deny policy.
  - `core/records_workspace.py`: fixed 2-argument `files_max_upload_mb` call, wired `ent_tenant_storage_quota_gb`, `files_antivirus_enabled`, and record retention years.

---

## 3. Files Changed & Created
- **Modified Protected Files (30 modified + 2 policy/memory files + 5 new protected files listed in `security/fix_requests/fix-070.md`):**
  - `PROJECT_MEMORY.md`, `api_server.py`, `core/coworker/background_dispatcher.py`, `core/llm_runtime.py`, `core/records_workspace.py`, `core/settings/api_v2.py`, `core/settings/definitions.py`, `core/settings/models.py`, `core/settings/registry.py`, `core/settings/resolver.py`, `core/settings/schema.py`, `core/settings/sections.py`, `core/settings/service.py`, `core/settings_service.py`, `core/universal_terminal/security_gateway.py`, `core/workforce_api.py`, `core/workforce_architecture.py`, `core/workforce_scheduler.py`, `tests/test_enterprise_settings_center.py`, `tests/test_settings_registry_phase1.py`, `tests/test_settings_v2_phase2.py`, `tests/test_settings_v2_ui_smoke.py`, `web/app.js`, `web/ura_core.js`, `web/ura_screens.js`, `web/ura_settings.js`, `web/ura_ui.css`, `security/protected_paths.yaml`, `security/protected_paths_step10.yaml`
- **Created Protected Files:**
  - `core/settings/presets.py`
  - `migrations/common/0046_step12_p3_settings_control_centre.sql`
  - `migrations/common/0046_step12_p3_settings_control_centre.down.sql`
  - `tests/test_prompt03_settings_control_centre.py`
  - `tests/settings_control_centre_ui_test.js`
- **Baseline / Governance Files Updated via `scripts/reseal_baselines_for_fix_lane.py` & Fix Lane:**
  - `security/fix_requests/fix-070.md`
  - `docs/baselines/STEP1-5_BASELINE.json` .. `docs/baselines/STEP1-9_BASELINE.json`
- **Documentation (Non-Protected):**
  - `docs/reviews/03-settings-control-centre-handoff.md`

---

## 4. Database Migrations & Rollback Verification
- **Migration:** `migrations/common/0046_step12_p3_settings_control_centre.sql` (applied idempotently in `core/settings/schema.py:ensure_schema` without altering `schema_files()` Phase 1 ordering).
- **Down Migration:** `migrations/common/0046_step12_p3_settings_control_centre.down.sql`.
- **Verified Execution:** SQLite `:memory:` up created `['llm_usage_ledger', 'settings_user_migration_state']`; down returned `[]`.
- **Feature / Branch Rollback Steps:**
  1. Run `migrations/common/0046_step12_p3_settings_control_centre.down.sql` to drop `llm_usage_ledger` and `settings_user_migration_state`.
  2. Check out `main` (`8453f707258bcd88540e3dc0d26781bd26546ea4`) to discard `settings-control-centre` branch changes cleanly.

---

## 5. Verification Evidence (Measured Post-Edit Results)

### Suite Results
| Command | Scope | Result | Notes |
|---|---|---|---|
| `pytest -v -s tests/test_prompt03_settings_control_centre.py` | Prompt 03 real-HTTP & JSDOM acceptance (`C1`–`C11`, `S4`) | **11 passed** (72.42s) | Initial failing-first run before implementation failed (`10 failed, 1 deselected`, exit 1); post-fix passes 11/11 (`[C10 REGISTRY WALK] total=323 enforced=112 not_applied=205 action=2 hidden=4`) |
| `pytest -q tests/test_settings_registry_phase1.py tests/test_settings_v2_phase2.py tests/test_settings_v2_ui_smoke.py tests/test_enterprise_settings_center.py tests/test_settings_enterprise_qualification.py tests/test_prompt02_records_company.py` | Settings V1/V2, qualification, & Prompt 02 regression | **141 passed** (119.91s) | Covers registry/schema, resolver/RBAC/approvals, 48-category qualification, and Prompt 02 records/company flows |
| `npm run build` | `node --check web/*.js && python3 -m compileall -q .` | **exit 0** | Clean syntax/bytecode compile |
| `npm run test:ui` | `python3 -m pytest tests/test_ui_shell_smoke.py -q` | **1 passed** (35.16s) | UI shell, RTL Arabic, Terminal lock card, routes, theme & palette |
| `validate_fix_lane(Path("."), strict_signatures=False / True)` | Rule 85 fix lane (`fix-001`..`fix-070`) | Structural **PASS**; Strict **FAIL** (unsigned) | Fail-closed as required awaiting OpenCode + Owner sign-off |
| `pytest -q tests/test_step6_preservation_contract.py tests/test_preservation_step7.py tests/test_preservation_step8.py tests/test_preservation_step9.py tests/test_preservation_step10.py tests/test_step10_preservation_missing_tag.py tests/test_step10b_fix_lane.py` | Step 6–10 preservation & fix-lane gate | **30 passed, 2 failed** (70.62s) | Step 6, 7, 8, 9, missing-tag, `test_step10b_fix_lane`, and disk hash verification for `STEP1-5`..`STEP1-9` **all passed**; `test_preservation_step10.py::test_02` and `test_05` flagged only 2 pre-existing non-Prompt-03 files (`security/OWNER_BETA_ATTESTATION.md` on `main` and untracked `security/incidents/2026-12-12-tool-authored-beta-attestation.json`) |

### Acceptance Matrix (`C1`–`C12`)
| # | Test | Status | Evidence |
|---|---|---|---|
| C1 | Change a setting, reload on another browser | **PASS** | `test_c1_setting_persists_from_server` (persisted via `/api/settings/v2`, read back after clean header/session lookup) |
| C2 | Old `localStorage` values migrated once, then ignored | **PASS** | `test_c2_and_c11_browser_ui_desktop_and_mobile` (`tests/settings_control_centre_ui_test.js` checks initial migration -> reload ignores stale `localStorage` in favor of server value) |
| C3 | Count of settings shown on screen >= 214 across 16 sections | **PASS** | `test_c3_registry_has_16_sections_and_at_least_214_settings` & `settings_control_centre_ui_test.js` (16 sections, 48 categories, 323 settings rendered) |
| C4 | Set `summarising` max output tokens to `50`, verify ledger | **PASS** | `test_c4_summarising_max_output_tokens_and_provider_test` (mock HTTP upstream captures `max_tokens=50` / `max_output_tokens=50`; `/api/llm/usage` records `requested_max_tokens=50`) |
| C5 | Department daily token cap stops / downgrades with visible reason | **PASS** | `test_c5_department_daily_token_cap_stops_and_downgrades` (verifies `switch_cheaper` downgrade + `stop` block with `DAILY_TOKEN_CAP_EXCEEDED` reason) |
| C6 | Disable agent type -> `SETTING_DISABLED`; enable -> restores | **PASS** | `test_c6_disable_agent_type_refuses_with_setting_disabled` (HTTP 403 `SETTING_DISABLED` on provision, succeeds when re-enabled) |
| C7 | Parallelism `Low` vs `High` measured concurrency matches preset table | **PASS** | `test_c7_parallelism_preset_low_vs_high_measured_concurrency` (`Low` max_parallel=2, `High` max_parallel=10 via `/api/workforces/dispatch-batch`) |
| C8 | Enter API key -> write-only masked, never returned or logged | **PASS** | `test_c8_secret_write_only_masked_never_returned_or_logged` (secret value absent from `/secrets`, `/values`, `/export`, `/audit`, and server logs) |
| C9 | Member without permission refused or queued for approval | **PASS** | `test_c9_member_without_permission_refused_and_approval_queued` (member gets HTTP 403 on protected keys; `ceo_autonomy_level` creates pending approval) |
| C10 | Registry walk prints `enforced` vs `NOT_APPLIED` counts | **PASS** | `test_c10_registry_enforcer_walk_and_counts` (`total=323 enforced=112 not_applied=205 action=2 hidden=4`) |
| C11 | Phone (390x844) and desktop (1440x900) search, filter, reset, history | **PASS** | `test_c2_and_c11_browser_ui_desktop_and_mobile` (`tests/settings_control_centre_ui_test.js` 20/20 assertions pass with zero overflow) |
| C12 | Full regression & preservation check | **PARTIAL** | Settings/UI/Prompt-02/Prompt-03 suites (**153 passed** after final fix), Steps 6–9 & fix-lane passed; `test_preservation_step10` still flags the 2 pre-existing `main`/untracked files (`OWNER_BETA_ATTESTATION.md` and `2026-12-12-tool-authored-beta-attestation.json`) |

---

## 6. Next Actions Required (OpenCode & Owner)
1. **OpenCode Independent Review:** Re-run `tests/test_prompt03_settings_control_centre.py`, `tests/test_ui_shell_smoke.py`, and preservation tests, audit the diff on branch `settings-control-centre`, write `docs/reviews/03-settings-control-centre-review.md`, and record `opencode_review` approval on `security/fix_requests/fix-070.md`.
2. **Pre-existing Step 10 Diff Item:** Decide whether to cover or remediate pre-existing `security/OWNER_BETA_ATTESTATION.md` and `security/incidents/2026-12-12-tool-authored-beta-attestation.json` before strict Step 10 acceptance.
3. **Human Owner Decision & Git Push:** Review the changes locally, apply human Owner sign-off where required by Rule 85, commit/merge, and push via GitHub when ready (per Standing Rule 6, no `git push` or owner signing was performed).
