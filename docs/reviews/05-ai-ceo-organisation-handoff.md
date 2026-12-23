# Prompt 05 Handoff — AI CEO Builds a Real Organisation

- **Branch:** `ai-ceo-organisation` (branched from `main` @ `b8a2a22`)
- **Fix Request:** `security/fix_requests/fix-078.md` (**unsigned**, `owner_signature.signed: false`)
- **Migration:** `0048_step12_p5_ai_ceo_organisation.sql` (SQLite `common/` + PostgreSQL 16 `pg/` with `ENABLE` & `FORCE ROW LEVEL SECURITY` + `.down.sql` rollbacks)

## What Existed Today (Verified Before Writing)
- `/api/auth/register` created companies in `OPERATIONAL` status with **0 departments and 0 employees**.
- `core/company_setup/build_workflow.py` ran `INTAKE`, `PLAN`, `LEGAL_PACK`, `VERIFY` cleanly while marking `RESEARCH`/`BUILD` as `SKIPPED` via `NullAdapter` (`tests/test_company_build_workflow.py` preserves this contract).
- `core/kpi/calculator.py` had empty-row bugs (`_compute_pass_rate` returned `100.0` with missing `count: 0`, masking `INSUFFICIENT_MEASUREMENTS`).
- `core/workforce_architecture.py` defaulted `sop_compliance_score` to `100.0` even when `total_executions == 0`, had no `human_required` blocking, and had no `formula` column on `kpi_definitions`.
- `packs/industries/reference_t2/` contained 16 T2 overlays (missing `restaurant_cafe`, `nonprofit`, `marketing_agency`, and lacking `source_url`/`checked_on` on regulatory entries).
- No unified HTTP surface existed for O1 build, O4 12 persisted corporate workflows, O6 Rule 11 capability-gap intake, O7 training evaluation gating & human SOP courses, or continuous evolution.

## Changes Delivered
1. **Database (`migrations/common/0048_*`, `migrations/pg/0048_*`, `core/org_builder/schema.py`):**
   - Additive columns on `kpi_definitions` (`formula`, `owner_employee_id`, `is_tailored`, `last_measured_value`, `last_measured_at`) and `corporate_positions` (`human_required`, `spending_limit_usd`, `escalation_path`, `allowed_tools_json`, `training_programme_id`, `review_schedule`).
   - 8 new tenant+company-isolated tables with PG16 forced RLS: `company_org_blueprints`, `company_regulatory_items`, `corporate_workflow_runs`, `org_capability_gaps`, `training_programmes`, `training_enrollments`, `org_cadence_runs`, `org_evolution_events`.
2. **Archetypes & Regulatory Library (`core/org_builder/archetypes.py` + 3 new T2 JSON overlays):**
   - 15+ corporate sectors (Hotel & Resort, Hospital & Clinic, Food Processing & Export, Restaurant & Cafe Group, Manufacturing, Retail & E-commerce, Wholesale/Distribution & Logistics, IT & Software Services, School & University, Real Estate & Construction, Agriculture, Bank/Finance & Insurance [prepare-only], Non-Profit, Professional Services, Media & Marketing Agency).
   - `filter_sourced_regulatory_items()` drops any item lacking an `http(s)` `source_url` or `checked_on`; every item is `PREPARE_FOR_OWNER` or `INFORM_ONLY` (`never_files: True`).
3. **10-Step Builder, Roles, KPIs, SOPs (`core/org_builder/builder.py`, `core/kpi/calculator.py`, `core/workforce_architecture.py`, `core/records_workspace.py`):**
   - `TEMPLATE_ONLY` fallback when no LLM is configured (`claimed_ai_designed: False`, SOPs/KPIs flagged `is_tailored: False`).
   - `AI_CEO` tailoring via `core.llm_runtime.llm_runtime.chat(..., task_class="planning")`.
   - `human_required` seats refuse `AI_EMPLOYEE` hiring and agent dispatch (`HUMAN_REQUIRED_POSITION`).
   - Every role gets 3+ KRAs, KPIs with `formula` & `data_source_feed` (`"no data yet"` when unmeasured), spending limits, escalation path, tools, training plan, and review schedule.
   - Auto-files into Records (`Strategy and board`, `SOP library`, `KRA and KPI`, `Training`).
4. **12 Corporate Workflows, O6 Capability Gaps, O7 Training & Continuous Evolution (`workflows.py`, `capability_gap.py`, `training.py`, `evolution.py`, `api.py`):**
   - All 12 workflows persisted in `corporate_workflow_runs`; reserved human approvals halt at `AWAITING_OWNER_APPROVAL`; `internal_audit` rejects self-audit.
   - O6 Rule 11 gate refuses missing/unapproved SPDX licences (`REFUSED_UNLICENSED`) and blocks agents from using employees as tools; approved tools route through Owner approval before registering.
   - O7 agent training failure sets `is_blocked=1`, blocking `check_dispatch_allowed` / `provision_agent` until re-certified; human SOP courses file completion certificates to `Training` without profiling.
   - Evolution (`POST /api/org/evolve`) bumps blueprint version, updates style/skills/tools/regulatory checks, and records `org_evolution_events`.
5. **Routes, Hooks, Settings & UI (`api_server.py`, `core/company_setup/service.py`, `core/workforce_api.py`, `core/settings/registry.py`, `web/org_builder_panel.js`, `web/ura_screens.js`, `web/index.html`, `.github/workflows/ci.yml`):**
   - Mounted `/api/org/*` & `/api/ceo/missions/delegate`; auto-bootstraps organisation on `/api/auth/register` and `CompanySetupService.submit_company()`.
   - Wired 5 Prompt 05 settings enforcers (`training_programmes_enabled`, `training_cadence`, `tools_sandboxed_exec`, `tools_authority_ceiling`, `tool_allow_network_egress`): `not_applied` reduced `159` → `154` (`enforced`: `180` → `185`, `broken: []`).
   - Added responsive Apple-style Organisation panel at `/organization` (`NAV` item `Organisation`, `ura_ui.css` tokens, `icons.js`).
   - Added `0048` migration and `tests/test_prompt05_ai_ceo_organisation.py` to PostgreSQL 16 CI job.

## Acceptance Test Results (`tests/test_prompt05_ai_ceo_organisation.py`)
| # | Test | Result |
|---|---|---|
| E1 | No model -> `TEMPLATE_ONLY`, zero AI claim | **PASS** |
| E2 | 40-room hotel brief with model -> org, roles, SOPs, KPIs, 12 workflows, cadence, pack, Records | **PASS** |
| E3 | 60-bed hospital brief -> distinct clinical org & checklist | **PASS** |
| E4 | Food-export plant brief -> distinct plant/QA/export org & checklist | **PASS** |
| E5 | Every KPI has formula & data_source_feed; unmeasured shows `"no data yet"` | **PASS** |
| E6 | Every role has KRAs, KPIs, decision rights, escalation, training plan | **PASS** |
| E7 | `human_required` role blocked from AI hiring/dispatch | **PASS** |
| E8 | Owner mission delegates down & returns verified evidence hashes upward | **PASS** |
| E9 | Manager evaluates measured KPIs; low score triggers retraining | **PASS** |
| E10 | O6 capability gap refuses unlicensed tool & governs licensed tool | **PASS** |
| E11 | Every regulatory item has `source_url` + `checked_on`, never auto-files | **PASS** |
| E12 | Training failure blocks agent dispatch; human SOP quiz files to Records | **PASS** |
| E13 | Regression, Settings ratchet, preservation & PG16 RLS | **PASS locally on SQLite** (`test_10_pg16_0048_tables_and_forced_rls` skipped locally; wired for PG16 CI) |

## Rollback Steps
1. Run `migrations/common/0048_step12_p5_ai_ceo_organisation.down.sql` (or `migrations/pg/0048_step12_p5_ai_ceo_organisation.down.sql` on PostgreSQL 16).
2. Revert branch `ai-ceo-organisation` commits.

## Owner Next Steps
1. Review `docs/reviews/05-ai-ceo-organisation-handoff.md` and run OpenCode independent review (`docs/reviews/05-ai-ceo-organisation-review.md`).
2. Push `ai-ceo-organisation` and verify PostgreSQL 16 CI runs `test_10_pg16_0048_tables_and_forced_rls`.
3. Sign `security/fix_requests/fix-078.md` only after independent review passes.
4. Connect a real LLM key on staging (`TEST` data) to test live AI CEO tailoring beyond the stub OpenRouter server.
